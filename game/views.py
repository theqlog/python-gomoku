"""One process owns the matches. A private seat token survives socket changes."""
import asyncio
import time
from collections import Counter
import secrets
from dataclasses import dataclass, field

from config import settings
from .game import Game
from .minimax import generate_next_move


@dataclass
class Match:
    game: Game
    browsers: set[str] = field(default_factory=set)
    activity: int = 0
    sockets: dict[str, str] = field(default_factory=dict)
    timers: dict[str, asyncio.TimerHandle] = field(default_factory=dict)
    scores: list[int] = field(default_factory=lambda: [0, 0])
    last: tuple | None = None
    challenger: str | None = None


games: dict[int, Match] = {}
connections: dict[str, tuple[Match, str]] = {}
sio = None


since = time.time_ns() // 1000000
counts = Counter()
hours = Counter()
browsers = set()


def record_start(match):
    match.activity = counts['last'] = time.time_ns() // 1000000
    counts['started'] += 1
    counts[match.game.game_type] += 1
    browsers.update(match.browsers)
    slot = match.activity // 3600000
    hours[slot] += 1
    for old in list(hours):
        if old <= slot - 24:
            del hours[old]


def statistics():
    now = time.time_ns() // 1000000
    ongoing = [m for m in games.values() if m.activity and not m.game.game_over]
    active = sum(now - m.activity < 900000 for m in ongoing)
    return dict(since=since, now=now, active=active, idle=len(ongoing) - active,
                waiting=sum(not m.activity for m in games.values()),
                started=counts['started'], finished=counts['finished'],
                browsers=len(browsers), last=counts.get('last'), hours=dict(hours),
                extra={'Against AI': counts['single'], 'Two players': counts['pvp'],
                       'Rematches': counts['rematches']})


def set_socketio_server(server):
    global sio
    sio = server


async def error(sid, message):
    await sio.emit('error', {'error_msg': message}, to=sid)


async def sync(match):
    game = match.game
    snapshot = {
        'id': game.game_id, 'names': game.player_names.copy(),
        'board': game.game_board.tolist(), 'turn': game.current_turn,
        'last': match.last, 'scores': match.scores.copy(),
        'over': game.game_over, 'line': [[int(r), int(c)] for r, c in game.winning_line],
        'challenge': game.get_player_index(match.challenger),
        'offline': [game.get_player_index(key) for key in match.timers],
    }
    # Send each player only their own credential.
    for key, sid in list(match.sockets.items()):
        await sio.emit('state', dict(snapshot, seat=game.get_player_index(key),
                                     token=key), to=sid)


async def attach(match, key, sid):
    timer = match.timers.pop(key, None)
    if timer:
        timer.cancel()
    old = match.sockets.get(key)
    if old:
        connections.pop(old, None)
    match.sockets[key] = sid
    connections[sid] = match, key
    if old:
        await sio.emit('end_game', 'Game opened in another tab.', to=old)
    await sync(match)


async def handle_resume(sid, data):
    if sid in connections:
        return
    room = data.get('id')
    key = data.get('token')
    match = games.get(room) if type(room) is int else None
    if not match or not isinstance(key, str) or key == settings.ai_id or key not in match.game.player_index:
        return await sio.emit('end_game', 'This game has expired.', to=sid)
    await attach(match, key, sid)


async def end(match, reason):
    if games.get(match.game.game_id) is not match:
        return
    del games[match.game.game_id]
    for timer in match.timers.values():
        timer.cancel()
    for sid in match.sockets.values():
        connections.pop(sid, None)
    for sid in list(match.sockets.values()):
        await sio.emit('end_game', reason, to=sid)


async def handle_disconnect(sid):
    seat = connections.pop(sid, None)
    if not seat:
        return
    match, key = seat
    del match.sockets[key]

    async def expire():
        if key in match.timers:
            await end(match, 'A player did not reconnect in time.')

    match.timers[key] = asyncio.get_running_loop().call_later(
        settings.reconnect_seconds, lambda: asyncio.create_task(expire()))
    await sync(match)


async def handle_leave(sid):
    if sid in connections:
        await end(connections[sid][0], 'A player left the game.')


async def enter(sid, data, create):
    if sid in connections:
        return
    room = data.get('gameID')
    name = data.get('playerName')
    if type(room) is not int or not 1 <= room <= settings.max_number_of_room:
        return await error(sid, 'Invalid game ID.')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 10:
        return await error(sid, 'Enter a name of up to 10 characters.')
    if create:
        mode = data.get('gameType')
        if mode not in (settings.game_type_single, settings.game_type_pvp):
            return await error(sid, 'Unknown game type.')
        if room in games:
            return await error(sid, 'Room already exists.')
        games[room] = Match(Game(room, mode))
    elif room not in games or len(games[room].game.player_id) != 1:
        return await error(sid, 'Room is full or unavailable.')
    match = games[room]
    key = secrets.token_urlsafe(32)
    match.game.add_player(key, name.strip())
    if match.game.game_type == settings.game_type_single:
        match.game.add_player(settings.ai_id, 'Computer')
    browser = data.get('browser')
    if isinstance(browser, str) and len(browser) == 36 and len(browsers) < 100000:
        match.browsers.add(browser)
    if len(match.game.player_id) == 2:
        record_start(match)
    await attach(match, key, sid)


async def handle_move(sid, data):
    if sid not in connections:
        return
    match, key = connections[sid]
    game = match.game
    move = data.get('moveIndex')
    if (len(game.player_id) != 2 or match.timers or
            not isinstance(move, list) or len(move) != 2 or
            any(type(n) is not int for n in move) or not game.process_move(key, move)):
        return await sync(match)
    match.last = tuple(move)
    if game.game_type == settings.game_type_single and not game.game_over:
        ai_move = generate_next_move(game, move)
        if ai_move is not None and game.process_move(settings.ai_id, tuple(map(int, ai_move))):
            match.last = tuple(map(int, ai_move))
    match.activity = counts['last'] = time.time_ns() // 1000000
    if game.game_over:
        counts['finished'] += 1
    if game.winning_line:
        match.scores[game.current_turn - 1] += 1
    await sync(match)


async def handle_rematch(sid, data):
    if sid not in connections:
        return
    match, key = connections[sid]
    game = match.game
    if not game.game_over or match.timers:
        return
    if game.game_type == settings.game_type_pvp and match.challenger in (None, key):
        match.challenger = key
    else:
        game.rematch()
        counts['rematches'] += 1
        record_start(match)
        if game.game_type == settings.game_type_pvp:
            game.current_turn = 1 if game.number_of_games % 2 else 2
        match.last = match.challenger = None
    await sync(match)


def get_game_context():
    room = secrets.randbelow(settings.max_number_of_room) + 1
    for _ in range(len(games)):
        if room not in games:
            break
        room = room % settings.max_number_of_room + 1
    return dict(game_id=room, num_of_cells_background=range(14),
                num_of_cells_board=range(15))
