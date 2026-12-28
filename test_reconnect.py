"""Run against a disposable, empty Gomoku instance with RECONNECT_SECONDS=3."""
import asyncio
import json
import sys
from websockets import connect


async def receive(ws, event='state'):
    packet = await asyncio.wait_for(ws.recv(), timeout=15)
    assert packet.startswith('42'), packet[:2]
    name, body = json.loads(packet[2:])
    assert name == event, name
    return body


async def send(ws, event, data):
    await ws.send('42' + json.dumps([event, data]))


async def client():
    ws = await connect(sys.argv[1].rstrip('/') + '/socket.io/?EIO=4&transport=websocket')
    assert (await ws.recv()).startswith('0')
    await ws.send('40')
    assert (await ws.recv()).startswith('40')
    return ws


async def run():
    host, guest, extra = await client(), await client(), await client()
    room = dict(gameID=76252, playerName='Host', gameType='pvp')
    await send(host, 'init_game', room)
    seat = dict(id=76252, token=(await receive(host))['token'])
    await send(guest, 'join_current_game', dict(room, playerName='Guest'))
    await receive(host)
    assert (await receive(guest))['token'] != seat['token']
    await send(extra, 'join_current_game', room)
    await receive(extra, 'error')
    await send(extra, 'resume', dict(seat, token='wrong'))
    await receive(extra, 'end_game')
    for i in range(9):
        await send((host, guest)[i % 2], 'move', {'moveIndex': [i % 2, i // 2]})
        state = await receive(host)
        await receive(guest)
        if i == 2:
            await host.close()
            assert (await receive(guest))['offline'] == [1]
            host = await client()
            await send(host, 'resume', seat)
            assert (await receive(host)) == state
            assert not (await receive(guest))['offline']
    assert state['over'] and state['scores'] == [1, 0]
    await send(guest, 'rematch', {})
    assert (await receive(host))['challenge'] == 2
    await receive(guest)
    await send(host, 'rematch', {})
    assert (await receive(host))['turn'] == 2
    assert not (await receive(guest))['over']
    await host.close()
    await receive(guest)
    await receive(guest, 'end_game')
    await send(extra, 'resume', seat)
    await receive(extra, 'end_game')
    await send(extra, 'init_game', dict(room, gameType='single'))
    await receive(extra)
    for i in range(15):
        await send(extra, 'move', {'moveIndex': [0, i]})
        state = await receive(extra)
        if state['over']:
            break
    assert state['over'] and state['line']
    await extra.close()
    await guest.close()
    print('PASS: seat validation, reconnect, win, rematch, expiry and computer play')


if __name__ == '__main__':
    asyncio.run(run())
