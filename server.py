# online_sneak_seek.py
# One file for both Seeker and Hider
# Requirements: pip install pygame websockets
8765
import pygame, asyncio, websockets, json, sys, random, math, threading, time

# ----- Config -----
CELL_W,CELL_H=24,24
MAP_COLS,MAP_ROWS=31,21
SCREEN_W = CELL_W*MAP_COLS*2
SCREEN_H = CELL_H*MAP_ROWS
FPS=60
NUM_KEYS=3
MAX_TRAPS=5
TRAP_RADIUS=12
SEEKER_SPEED=2.0
HIDER_SPEED=2.2
FOV=math.radians(70)
MAX_VIEW_DIST=600

WHITE=(255,255,255)
BLACK=(0,0,0)
RED=(200,40,40)
BLUE=(80,120,240)
YELLOW=(240,220,80)
BROWN=(100,60,20)
HOLLOW_GRAY=(180,180,180)

# ----- Pygame Init -----
pygame.init()
screen=pygame.display.set_mode((SCREEN_W,SCREEN_H))
pygame.display.set_caption("Sneak vs Seek")
clock=pygame.time.Clock()
font=pygame.font.SysFont(None,22)

# ----- Role and server -----
role=input("Enter role (seeker/hider): ").strip().lower()
server_url=input("Enter WebSocket URL (ws://...): ").strip()

# ----- Maze Functions -----
def carve_maze(cols, rows):
    grid = [[1 for _ in range(cols)] for __ in range(rows)]
    start = (1,1); grid[1][1] = 0
    stack = [start]; dirs = [(2,0),(-2,0),(0,2),(0,-2)]
    while stack:
        x,y = stack[-1]; random.shuffle(dirs)
        carved=False
        for dx,dy in dirs:
            nx,ny = x+dx,y+dy
            if 1<=nx<cols-1 and 1<=ny<rows-1 and grid[ny][nx]==1:
                grid[y+dy//2][x+dx//2]=0
                grid[ny][nx]=0
                stack.append((nx,ny)); carved=True; break
        if not carved: stack.pop()
    return grid

def random_empty_cell(grid):
    rows,cols=len(grid),len(grid[0])
    while True:
        x=random.randrange(1,cols-1,2)
        y=random.randrange(1,rows-1,2)
        if grid[y][x]==0: return (x,y)

def px_to_cell(px,py):
    return int(px//CELL_W),int(py//CELL_H)

def cast_ray(grid,ox,oy,angle):
    sin_a=math.sin(angle); cos_a=math.cos(angle); step=2; dist=0.0
    while dist<MAX_VIEW_DIST:
        dist+=step
        x=ox+cos_a*dist; y=oy+sin_a*dist
        cx,cy=px_to_cell(x,y)
        if cy<0 or cy>=len(grid) or cx<0 or cx>=len(grid[0]): return dist,(x,y),(cx,cy)
        if grid[cy][cx]==1: return dist,(x,y),(cx,cy)
    return MAX_VIEW_DIST,(ox+cos_a*MAX_VIEW_DIST,oy+sin_a*MAX_VIEW_DIST),None

# ----- Maze & Game State -----
grid=carve_maze(MAP_COLS,MAP_ROWS)
keys=[random_empty_cell(grid) for _ in range(NUM_KEYS)]
exit_cell=None
for x in range(MAP_COLS-2,0,-1):
    for y in range(1,MAP_ROWS-1):
        if grid[y][x]==0: exit_cell=(x,y); break
    if exit_cell: break

seeker_pos_px = [random_empty_cell(grid)[0]*CELL_W+CELL_W//2, random_empty_cell(grid)[1]*CELL_H+CELL_H//2]
hider_pos_px = [random_empty_cell(grid)[0]*CELL_W+CELL_W//2, random_empty_cell(grid)[1]*CELL_H+CELL_H//2]
traps=[]
door_open=False
keys_collected=0
seeker_angle=0.0

# ----- Draw Functions -----
def draw_map(surface,grid):
    for r in range(len(grid)):
        for c in range(len(grid[0])):
            px,py=c*CELL_W,r*CELL_H
            rect=pygame.Rect(px,py,CELL_W,CELL_H)
            pygame.draw.rect(surface,BROWN if grid[r][c]==1 else (40,40,40),rect)
    # keys
    for kx,ky in keys:
        if kx is not None:
            pygame.draw.circle(surface,YELLOW,(kx*CELL_W+CELL_W//2,ky*CELL_H+CELL_H//2),CELL_W//3)
    # traps
    for tx,ty in traps: pygame.draw.circle(surface,HOLLOW_GRAY,(int(tx),int(ty)),TRAP_RADIUS,2)
    # players
    sx,sy=seeker_pos_px; hx,hy=hider_pos_px
    pygame.draw.circle(surface,BLUE,(int(sx),int(sy)),CELL_W//2)
    pygame.draw.circle(surface,RED,(int(hx),int(hy)),CELL_W//2)

def render_first_person(surface,grid,ox,oy,view_angle):
    w,h=surface.get_size(); half_h=h//2
    surface.fill(BLACK)
    pygame.draw.rect(surface,(30,30,30),(0,half_h,w,half_h))
    pygame.draw.rect(surface,(10,10,20),(0,0,w,half_h))
    for col in range(w):
        ray_angle=view_angle-FOV/2+FOV*(col/w)
        dist,hitpos,cell=cast_ray(grid,ox,oy,ray_angle)
        if dist<=0: continue
        corrected=dist*math.cos(ray_angle-view_angle)
        if corrected<=0.1: corrected=0.1
        wall_h=min(h,int((CELL_W*200)/corrected))
        color_scale=max(30,min(255,5000//(1+int(corrected))))
        wall_color=(color_scale,color_scale//1.6,color_scale//2)
        pygame.draw.line(surface,wall_color,(col,half_h-wall_h//2),(col,half_h+wall_h//2))

# ----- Networking -----
async def network_loop():
    global hider_pos_px,seeker_pos_px,traps,keys,door_open,keys_collected
    async with websockets.connect(server_url) as ws:
        await ws.recv()  # identify
        await ws.send(json.dumps({"role":role}))
        while True:
            # send own state
            msg = {"pos":hider_pos_px if role=="hider" else seeker_pos_px}
            if role=="seeker" and traps:
                msg["trap"]=traps[-1]
            await ws.send(json.dumps(msg))
            # receive state
            try:
                data=await ws.recv()
                state_msg=json.loads(data)
                if state_msg["type"]=="state":
                    state=state_msg["state"]
                    seeker_pos_px[:] = state["seeker_pos"]
                    hider_pos_px[:] = state["hider_pos"]
                    traps[:] = state["traps"]
                    keys[:] = state["keys"]
                    door_open = state["door_open"]
                    keys_collected = state["keys_collected"]
            except: pass
            await asyncio.sleep(0.016)

def start_network():
    asyncio.run(network_loop())

threading.Thread(target=start_network,daemon=True).start()

# ----- Main Loop -----
running=True
while running:
    dt=clock.tick(FPS)/1000.0
    for event in pygame.event.get():
        if event.type==pygame.QUIT: running=False
        elif event.type==pygame.MOUSEMOTION and role=="seeker":
            mx,my=event.pos
            seeker_angle=math.atan2(my-seeker_pos_px[1],mx-seeker_pos_px[0])
        elif event.type==pygame.KEYDOWN and role=="seeker":
            if event.key==pygame.K_SPACE and len(traps)<MAX_TRAPS:
                traps.append(seeker_pos_px[:])

    keys_pressed=pygame.key.get_pressed()
    if role=="hider":
        mvx=mvy=0; spd=HIDER_SPEED
        if keys_pressed[pygame.K_UP]: mvy-=1
        if keys_pressed[pygame.K_DOWN]: mvy+=1
        if keys_pressed[pygame.K_LEFT]: mvx-=1
        if keys_pressed[pygame.K_RIGHT]: mvx+=1
        if mvx!=0 or mvy!=0:
            norm=math.hypot(mvx,mvy)
            mvx=mvx/norm*spd*CELL_W*dt; mvy=mvy/norm*spd*CELL_H*dt
            hider_pos_px[0]+=mvx; hider_pos_px[1]+=mvy
    else:
        mvx=mvy=0; spd=SEEKER_SPEED
        if keys_pressed[pygame.K_w]: mvy-=1
        if keys_pressed[pygame.K_s]: mvy+=1
        if keys_pressed[pygame.K_a]: mvx-=1
        if keys_pressed[pygame.K_d]: mvx+=1
        if mvx!=0 or mvy!=0:
            norm=math.hypot(mvx,mvy)
            mvx=mvx/norm*spd*CELL_W*dt; mvy=mvy/norm*spd*CELL_H*dt
            seeker_pos_px[0]+=mvx; seeker_pos_px[1]+=mvy

    # Draw
    screen.fill(BLACK)
    if role=="hider":
        draw_map(screen,grid)
    else:
        render_first_person(screen,grid,seeker_pos_px[0],seeker_pos_px[1],seeker_angle)
    hud=font.render(f"Keys: {keys_collected}/{NUM_KEYS} Door: {'Open' if door_open else 'Closed'}",True,WHITE)
    screen.blit(hud,(8,8))
    pygame.display.flip()

pygame.quit()
sys.exit()
