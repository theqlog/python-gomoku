'use strict';
function browserId() {
    try {
        const id = localStorage.getItem('gomoku.browser') || crypto.randomUUID();
        localStorage.setItem('gomoku.browser', id);
        return id;
    } catch { return null; }
}
const socket = io({path: new URL('socket.io', document.baseURI).pathname});
const storageKey = 'gomoku.seat';
const byId = id => document.getElementById(id);
const form = byId('start-form');
const greeting = byId('greeting-card');
const banner = byId('game-over-banner');
const submit = form.querySelector('[type=submit]');
const message = document.createElement('p');
message.className = 'game-message text-center';
form.prepend(message);
let canPlay = false;
let leaving = false;
submit.disabled = true;

function updateForm() {
    const human = byId('pvp').checked;
    const join = human && byId('join-game-btn').checked;
    byId('join-game-btn').disabled = !human;
    byId('game-info-wrapper').classList.toggle('hidden', !human);
    byId('game-info').classList.toggle('hidden', join);
    byId('join-game').classList.toggle('hidden', !join);
    const input = form.elements['active-game-id'];
    input.required = join;
    input.disabled = !join;
}
form.onchange = updateForm;
updateForm();

form.onsubmit = event => {
    event.preventDefault();
    if (!socket.connected || submit.disabled) return;
    submit.disabled = true;
    const data = new FormData(form);
    const join = data.has('active-game-id');
    socket.emit(join ? 'join_current_game' : 'init_game', {
        browser: browserId(),
        gameID: Number(join ? data.get('active-game-id') : byId('game-id').textContent),
        gameType: data.get('game-type'),
        playerName: data.get('player-name')
    });
};

function panel(text, action, label) {
    const box = document.createElement('div');
    box.className = 'greeting-wrapper p-3 w-100 fs-4 game-message text-center';
    box.textContent = text;
    if (action) {
        const button = document.createElement('button');
        button.className = 'arcade-button m-2';
        button.textContent = label;
        button.onclick = action;
        box.append(button);
    }
    byId('greeting-content').replaceChildren(box);
    greeting.classList.remove('hidden');
    banner.classList.add('hidden');
}

function restart(event) {
    event.preventDefault();
    leaving = true;
    sessionStorage.removeItem(storageKey);
    if (socket.connected) socket.timeout(1200).emit('leave', () => location.reload());
    else location.reload();
}
document.querySelectorAll('.restart').forEach(link => link.onclick = restart);

socket.on('connect', () => {
    const saved = sessionStorage.getItem(storageKey);
    if (saved) {
        socket.emit('resume', JSON.parse(saved));
    } else {
        message.textContent = '';
        submit.disabled = false;
    }
});
function offline() {
    canPlay = false;
    submit.disabled = true;
    if (sessionStorage.getItem(storageKey)) panel('Reconnecting…');
    else message.textContent = 'Reconnecting…';
}
socket.on('disconnect', offline);
socket.on('connect_error', offline);
socket.on('error', data => {
    message.textContent = data.error_msg;
    submit.disabled = false;
});
socket.on('end_game', reason => {
    sessionStorage.removeItem(storageKey);
    canPlay = false;
    if (!leaving) panel(reason, restart, 'New game');
});

byId('game-board').onclick = event => {
    if (!canPlay || !event.target.classList.contains('node')) return;
    canPlay = false;
    socket.emit('move', {moveIndex: event.target.id.split('-').slice(1).map(Number)});
};
function rematch() {
    if (socket.connected) socket.emit('rematch', {});
}

socket.on('state', game => {
    if (leaving) return;
    sessionStorage.setItem(storageKey, JSON.stringify({id: game.id, token: game.token}));
    const me = game.seat - 1;
    const other = 1 - me;
    canPlay = false;
    if (game.names.length === 1) return panel('Waiting for a friend · Game ID ' + game.id);
    greeting.classList.add('hidden');
    banner.classList.add('hidden');
    byId('score').textContent =
        game.names[me] + '  ' + game.scores[me] + ' – ' + game.scores[other] + '  ' + game.names[other];
    game.board.forEach((row, r) => row.forEach((value, c) => {
        const cell = byId('cell-' + r + '-' + c);
        cell.className = 'table-cell ' + (!value ? 'node' : value === game.seat ? 'my-node' : 'opponent-node');
        cell.textContent = '';
        if (game.last && game.last[0] === r && game.last[1] === c) cell.classList.add('latest-index');
    }));
    for (const [r, c] of game.line) {
        const cell = byId('cell-' + r + '-' + c);
        cell.classList.add('winning-index');
        cell.textContent = '★';
    }
    const status = byId('turn-status');
    canPlay = !game.over && !game.offline.length && game.turn === game.seat;
    status.className = canPlay ? 'my-turn' : 'opponent-turn';
    status.lastChild.textContent = game.offline.length ? 'Waiting for reconnect…' :
        game.over ? 'Game over' : canPlay ? 'Your turn' : 'Thinking…';
    if (!game.over || game.offline.length) return;
    if (game.challenge === game.seat) return panel('Waiting for rematch…');
    if (game.challenge) return panel('Play again?', rematch, 'Accept');
    byId('result').textContent = !game.line.length ? 'Tie' : game.turn === game.seat ? 'You won' : 'You lost';
    banner.classList.remove('hidden');
});

async function copyGameId(button) {
    const id = byId('game-id').textContent.trim();
    try {
        await navigator.clipboard.writeText(id);
        button.textContent = 'Copied!';
        setTimeout(() => button.textContent = 'Copy', 2000);
    } catch {
        window.prompt('Copy game ID', id);
    }
}
