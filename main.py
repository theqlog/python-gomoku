import socketio
import base64
import secrets
from fastapi.responses import JSONResponse, Response
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from config import settings
from game import views

app = FastAPI(title=settings.app_name, version=settings.version)
sio = socketio.AsyncServer(async_mode='asgi', async_handlers=False)
socket_app = socketio.ASGIApp(sio, app)
app.mount('/static', StaticFiles(directory='static'), name='static')
templates = Jinja2Templates(directory='templates')
views.set_socketio_server(sio)


@sio.event
async def disconnect(sid, reason=None):
    await views.handle_disconnect(sid)


@sio.event
async def init_game(sid, data):
    await views.enter(sid, data, create=True)


@sio.event
async def join_current_game(sid, data):
    await views.enter(sid, data, create=False)


sio.on('resume', views.handle_resume)
sio.on('leave', views.handle_leave)
sio.on('move', views.handle_move)
sio.on('rematch', views.handle_rematch)


@app.get('/')
async def index(request: Request):
    return templates.TemplateResponse(request=request, name='board_game.html',
                                      context=views.get_game_context(),
                                      headers={'Cache-Control': 'no-store'})


@app.get('/stat', include_in_schema=False)
async def stat(request: Request):
    headers = {'Cache-Control': 'private, no-store', 'X-Robots-Tag': 'noindex, nofollow'}
    if not settings.stat_password:
        return Response(status_code=404, headers=headers)
    expected = b'Basic ' + base64.b64encode(('arcade:' + settings.stat_password).encode())
    if not secrets.compare_digest(request.headers.get('authorization', '').encode(), expected):
        headers['WWW-Authenticate'] = 'Basic realm="Game stats"'
        return Response(status_code=401, headers=headers)
    return JSONResponse(views.statistics(), headers=headers)


@app.get('/health')
async def health_check():
    return dict(status='healthy', games_active=len(views.games), version=settings.version)


@app.get('/api/games')
async def get_games():
    return dict(total_games=len(views.games), games=[
        dict(id=g.game_id, type=g.game_type, players=len(g.player_id),
             moves=g.number_of_moves, game_over=g.game_over)
        for g in (match.game for match in views.games.values())
    ])


if __name__ == '__main__':
    import uvicorn
    uvicorn.run('main:socket_app', host=settings.host, port=settings.port, reload=settings.reload)
