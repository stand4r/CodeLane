"""Render a native-resolution, 1080p product film. No external services."""
from pathlib import Path
import math
import imageio.v2 as io
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'media'/'interactive-overview'
W,H,FPS=1920,1080,24
INTRO,OUTRO=3.5,4
LEGACY_CHAPTERS=[(0,'01 / ПРОЕКТ','Весь проект перед вами','Файлы, задачи и изменения'),(6,'02 / НАВИГАЦИЯ','Найдите нужное','Поиск по проекту'),(11,'03 / СЦЕНАРИИ','От идеи к действию','План рядом с кодом'),(17,'04 / GIT','Контроль изменений','Ветки, индекс и коммиты'),(25,'05 / ЗАПУСК','Написали. Проверили.','Терминал и результаты тестов')]

def font(n,bold=False):
 return ImageFont.truetype('C:/Windows/Fonts/'+('segoeuib.ttf' if bold else 'segoeui.ttf'),n)
F={n:font(n) for n in [18,20,24,28,32,40,52,74,112]}
F[113]=font(112,True)
def ease(x):
 x=max(0,min(1,x)); return x*x*(3-2*x)
def mark(d,x,y,h):
 for i,c in enumerate(['#288fff','#6cdbff']):
  a=x+i*h*.39
  d.polygon([(a+h*.29,y),(a+h*.55,y),(a+h*.26,y+h),(a,y+h)],fill=c)
def bg(t):
 # Render at full output resolution; smooth moving illumination behind vector-like typography.
 y,x=np.mgrid[0:H:4,0:W:4]
 g=np.exp(-((x-(1300+100*math.sin(t*.3)))**2+(y-350)**2)/350000)
 a=np.stack([6+g*8,11+g*23,22+g*45],-1).astype('uint8')
 return Image.fromarray(a).resize((W,H),Image.Resampling.BICUBIC)
def titlecard(t,end=False):
 im=bg(t);d=ImageDraw.Draw(im)
 for x in range(0,W,96):d.line((x,0,x,H),fill='#142031',width=1)
 for y in range(0,H,96):d.line((0,y,W,y),fill='#142031',width=1)
 k=ease(t/.85);dx=int((1-k)*50)
 mark(d,120,105,46);d.text((180,97),'Kvelyra',font=F[40],fill='#eff6ff')
 d.text((120+dx,310),'ВАШ СЛЕДУЮЩИЙ ПРОЕКТ' if end else 'ОДНО ПРОСТРАНСТВО ДЛЯ ВАШИХ ИДЕЙ',font=F[20],fill='#72cfff')
 d.text((112+dx,372),'Начните с Kvelyra.' if end else 'Ваш код.',font=F[113],fill='#f2f6ff')
 d.text((112+dx,510),'Создавайте в своём ритме.' if end else 'Ваш поток.',font=F[74] if end else F[113],fill='#83b4e5')
 d.text((120,720),'Редактор · Git · Терминал · ИИ-агент',font=F[32],fill='#a8b8ce')
 d.rounded_rectangle((120,825,780,903),radius=15,fill='#a3dfff' if end else '#10263e',outline='#3979a3')
 d.text((151,843),'github.com/stand4r/Kvelyra' if end else 'Знакомство с реальным интерфейсом →',font=F[28],fill='#071321' if end else '#b5dcf8')
 d.text((120,1005),'WINDOWS + LINUX  /  OPEN SOURCE',font=F[18],fill='#728ba7')
 # Small orbital brand motif, away from the copy.
 cx,cy=1600,540
 for r in [140,220,310]:d.ellipse((cx-r,cy-r,cx+r,cy+r),outline='#23517a',width=2)
 angle=t*.3
 for r in [140,220,310]:
  px=cx+r*math.cos(angle+r);py=cy+r*math.sin(angle+r)
  d.ellipse((px-5,py-5,px+5,py+5),fill='#67ccff')
 mark(d,1510,450,180)
 return im

def main():
 import json
 manifest=json.loads((OUT/'features.json').read_text('utf-8'))
 scenes=manifest['scenes'];total=manifest['duration']
 run=json.loads((OUT/'scenes'/'agent-run.json').read_text('utf-8'))
 if not run.get('completed') or not run.get('answer') or '\u0427\u0430\u0441\u0442\u0438\u0447\u043d\u044b\u0439 \u0438\u0442\u043e\u0433' in run['answer']:
  raise RuntimeError('The agent recording must finish successfully before publishing this cut.')
 clips=json.loads((OUT/'scenes'/'live-clips.json').read_text('utf-8'))
 live=run['frames']
 clips['agent-working']={'start':clips[live[0]]['start'],'end':clips[live[-1]]['end']}
 source=io.get_reader(str(ROOT/'assets'/'kvelyra-showcase-live.mp4'),input_params=['-threads','1'])
 sources={None:source}
 # Native window capture drives scene motion without cropping or camera zoom.
 previous_screen=None
 with io.get_writer(str(OUT/'Kvelyra-film.mp4'),fps=FPS,codec='libx264',macro_block_size=1,ffmpeg_params=['-crf','16','-preset','veryfast','-threads','2','-movflags','+faststart']) as writer:
  for n in range(round(total*FPS)):
   t=n/FPS
   if t<INTRO:im=titlecard(t)
   elif t>=total-OUTRO:im=titlecard(t-(total-OUTRO),True)
   else:
    index=max(i for i,scene in enumerate(scenes) if t>=scene['start'])
    scene=scenes[index];local=t-scene['start'];progress=local/scene['duration']
    clip=clips[scene['file']]
    video=clip.get('video')
    if video not in sources:
     sources[video]=io.get_reader(str(ROOT/'assets'/video),input_params=['-threads','1'])
    source=sources[video]
    source_meta=source.get_meta_data();source_fps=source_meta['fps']
    source_time=clip['start']+max(0,clip['end']-clip['start']-1/source_fps)*progress
    source_index=min(int(source_time*source_fps),int(source_meta['duration']*source_fps)-2)
    shot=(Image.open(OUT/'scenes'/(scene['file']+'.png')).convert('RGB') if scene['file'] in {'templates','agent-planner','agent-mcp'} else Image.fromarray(source.get_data(max(0,source_index))))
    # Keep the entire application visible at a constant scale in every scene.
    screen=shot if shot.size==(W,1008) else shot.resize((W,1008),Image.Resampling.LANCZOS)
    im=Image.new('RGB',(W,H),'#080e19')
    if previous_screen is not None and local<.32:
     offset=round(W*ease(local/.32))
     im.paste(previous_screen,(-offset,72));im.paste(screen,(W-offset,72))
     d=ImageDraw.Draw(im);d.line((W-offset,72,W-offset,H),fill='#61c7ff',width=3)
    else:im.paste(screen,(0,72))
    d=ImageDraw.Draw(im);mark(d,26,21,28)
    d.text((70,13),'Kvelyra',font=F[28],fill='#eff6ff');d.line((240,18,240,54),fill='#2b4157')
    d.text((265,23),f'{index+1:02d} / {len(scenes):02d}',font=F[18],fill='#65cbff')
    d.text((390,13),scene['headline'],font=F[28],fill='#eff6ff')
    sub=scene['subtitle'];box=d.textbbox((0,0),sub,font=F[18]);d.text((W-28-(box[2]-box[0]),23),sub,font=F[18],fill='#9ab3cd')
    d.rectangle((0,69,int(W*progress),71),fill='#62caff')
    if local>scene['duration']-.1:previous_screen=screen.copy()
    if abs(local-1)<1/FPS:im.save(OUT/f"preview-scene-{index+1:02d}.jpg",quality=95,subsampling=0)
   if n==36:im.save(OUT/'poster.jpg',quality=97,subsampling=0)
   writer.append_data(np.asarray(im))
   if n%240==0:print(f'Render {t:.0f}/{total:.0f}s',flush=True)
 for reader in sources.values():reader.close()
 print(f'Complete: {W}x{H}, {FPS}fps, {total:.2f}s')
if __name__=='__main__':main()
