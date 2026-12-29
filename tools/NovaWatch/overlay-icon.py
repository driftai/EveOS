
"""Read-only classifier for native overlay pixels or a tiny overlay-anchored screen crop.
No transcript is read. Opt-in preview returns only the matcher crop over loopback.
"""
import cv2
import numpy as np

SCALES=(.75,.80,.90,1.0,1.10,1.20,1.25,1.33,1.50)
def match(gray,tpl,scale,roi=None):
    x0,y0,x1,y1=roi or (0,0,gray.shape[1],gray.shape[0])
    x0,y0=max(0,x0),max(0,y0)
    x1,y1=min(x1,gray.shape[1]),min(y1,gray.shape[0])
    w,h=max(1,round(tpl.shape[1]*scale)),max(1,round(tpl.shape[0]*scale))
    if x1-x0<w or y1-y0<h:return (-1,None)
    t=cv2.resize(tpl,(w,h),interpolation=cv2.INTER_LINEAR)
    result=cv2.matchTemplate(gray[y0:y1,x0:x1],t,cv2.TM_CCOEFF_NORMED)
    _, hi, _, xy=cv2.minMaxLoc(result)
    return (float(hi),(x0+xy[0],y0+xy[1],w,h))

def best(gray,templates,scales=SCALES,roi=None):
    return max(((*match(gray,t,s,roi),s) for t in templates for s in scales),key=lambda p:p[0])

def check(gray,templates,require_ghost=False,anchor=None,expected_name=None,diagnostics=None):
    if gray is None or gray.ndim!=2 or gray.size==0 or gray.size>6_000_000:
        return {'ghost':'unavailable','nameplate':'unavailable','pen':'unavailable'}
    g=best(gray,templates['ghost'])
    name_roi=None
    if expected_name is not None and g[1] and g[0]>=.72:
        gx,gy,gw,gh=g[1]
        mid=gx+gw//2
        name_roi=(mid-round(gw*.69),gy+round(gh*.96),mid+round(gw*.69),gy+round(gh*1.55))
    name=best(gray,templates['name'],SCALES,name_roi); n=name[1]
    if diagnostics is not None:
        diagnostics['scores']={'ghost':round(g[0],3),'nameplate':round(name[0],3),'pen':None}
        diagnostics['thresholds']={'ghost':.72,'nameplate':.77,'pen':.73}
        diagnostics['reason']='nameplate did not meet the threshold'
        diagnostics['matches']={'ghost':g[1],'nameplate':n}
        # A failed name match must not suppress diagnostic evidence for the icon.
        # Search only below the ghost at its own scale and alignment. This
        # candidate is not used for classification, even if it scores highly.
        if g[1] and g[0]>=.72:
            gx,gy,gw,gh=g[1]
            mid=gx+gw//2
            pen_region=(mid-round(gw*.45),gy+round(gh*1.19),
                        mid+round(gw*.45),gy+round(gh*2.08))
            independent=best(gray,templates['pen'],SCALES,pen_region)
            diagnostics['scores']['penNearGhost']=round(independent[0],3) if independent[1] else None
            diagnostics['matches'].update(penNearGhost=independent[1],penSearchRegion=pen_region)
    if not n or name[0]<.77:
        return {'ghost':'present' if g[0]>=.72 else 'unavailable','nameplate':'unavailable','pen':'unavailable'}
    x,y,w,h=n
    cx=x+w//2
    # Anchor icon to the detected Nova name: same column, immediately below the text.
    # The live desktop can place the same pen left of center when its
    # Thinking caption appears. Keep the same size threshold and vertical fence,
    # and expand only the search inside the already verified app crop.
    left=.95 if expected_name is not None else .40
    roi=(cx-round(w*left),y+round(h*.95),cx+round(w*.40),y+round(h*4.1))
    pen=best(gray,templates['pen'],SCALES,roi)
    aligned=bool(g[1] and g[0]>=.72 and 0<y-g[1][1]<max(30,h*12)
        and abs(cx-(g[1][0]+g[1][2]//2))<=max(5,w*.38))
    near=anchor is None or (abs(cx-anchor[0])<=max(22,w*1.35) and abs(y-anchor[1])<=max(45,h*7))
    if expected_name is not None:
        ex,tolerance=expected_name
        near=near and abs(cx-ex)<=tolerance
    status='present' if pen[0]>=.73 and (not require_ghost or aligned) and near else 'unavailable'
    if diagnostics is not None:
        diagnostics['scores']['pen']=round(pen[0],3) if pen[1] else None
        diagnostics['reason']=('matched' if status=='present' else 'ghost missing or not aligned with nameplate'
            if require_ghost and not aligned else 'nameplate outside its expected region' if not near
            else 'pen search region too small' if not pen[1] else 'pen did not meet the threshold')
    return {'ghost':'present' if g[0]>=.72 else 'unavailable','nameplate':'present' if near else 'unavailable','pen':status}


def clip_region(anchor, overlay, monitor, scale):
    """Physical screen coordinates, possibly negative on secondary monitors."""
    x,y=anchor
    s=max(.75,min(1.5,scale))
    box=(max(overlay[0],monitor[0],x-round(84*s)),
         max(overlay[1],monitor[1],y-round(76*s)),
         min(overlay[2],monitor[2],x+round(85*s)),
         min(overlay[3],monitor[3],y+round(124*s)))
    return box if box[2]-box[0]>=45 and box[3]-box[1]>=55 else None

def app_anchor(left,top,width,scale,contentRect=None,height=None):
    # The message composer is centered in the actual content column.
    # Only use the visible composer rectangle, never its text.
    if contentRect and height is not None:
        x,y,w,h=contentRect
        if left<=x<x+w<=left+width and top<=y<y+h<=top+height and y-top>=height*.5 and w>=45*scale and h<=100*scale:
            return (round(x+w/2),top+round(72*scale)),True
    return (left+round(width/2)+round(26*scale),top+round(72*scale)),False


def visible_band(top,bottom,step,min_h,clear):
    if clear(top,bottom):return top,bottom
    for trim in range(step,bottom-top-min_h+1,step):
        for pair in ((top+trim,bottom),(top,bottom-trim)):
            if clear(*pair):return pair
    return None

if __name__=='__main__':
    import ctypes as c, ctypes.wintypes as w, json, sys, base64
    from datetime import datetime, timezone
    from pathlib import Path
    from PIL import Image
    u=c.windll.user32; d=c.windll.dwmapi
    # Keep native coordinates physical for mixed display scaling.
    u.SetProcessDpiAwarenessContext(c.c_void_p(-4))
    h=int(sys.argv[1]); owner=int(sys.argv[2]); app_region='--app-region' in sys.argv[3:]; preview='--preview' in sys.argv[3:]; score_only='--scores-only' in sys.argv[3:]
    name=c.create_unicode_buffer(100); u.GetClassNameW(h,name,100)
    title=c.create_unicode_buffer(100); u.GetWindowTextW(h,title,100)
    pid=w.DWORD(); u.GetWindowThreadProcessId(h,c.byref(pid))
    aff=w.DWORD(); cloaked=w.DWORD(); r=w.RECT()
    expected=("Chrome_WidgetWin_1","ChatGPT") if app_region else ("CodexComputerUseCursorOverlay","Codex Computer Use Cursor Overlay")
    unavailable={'ghost':'unavailable','nameplate':'unavailable','pen':'unavailable'}
    info={'method':'ChatGPT app screen region' if app_region else 'native cursor window',
          'timestamp':None,'windowBounds':None,'scale':None,'expected':None,
          'actual':None,'dimensions':None,'scores':None,'reason':None}
    def finish(result=None,reason=None):
        if reason:info['reason']=reason
        if not info['timestamp']:info['timestamp']=datetime.now(timezone.utc).isoformat()
        value=dict(result or unavailable)
        if preview or score_only:value['preview']=info
        print(json.dumps(value));sys.exit(0)
    def evaluate(crop,method,actual,**kwargs):
        info.update(method=method, actual=list(actual), dimensions=[crop.shape[1],crop.shape[0]],
                    timestamp=datetime.now(timezone.utc).isoformat(),scores=None,reason=None)
        info.pop('image',None)
        result=check(crop,templates,require_ghost=True,diagnostics=info if preview or score_only else None,**kwargs)
        if preview and 0<crop.shape[1]<=320 and 0<crop.shape[0]<=360:
            ok,buf=cv2.imencode('.jpg',crop,[cv2.IMWRITE_JPEG_QUALITY,78])
            if ok:info['image']=base64.b64encode(buf).decode('ascii')
        return result
    if (name.value,title.value)!=expected or pid.value!=owner:finish(reason='window title, class or process identity changed')
    if not u.GetWindowRect(h,c.byref(r)):finish(reason='Windows did not return window bounds')
    info['windowBounds']=[r.left,r.top,r.right,r.bottom]
    info['scale']=(u.GetDpiForWindow(h) or 96)/96
    if not u.IsWindowVisible(h) or u.IsIconic(h):finish(reason='target window hidden or minimized')
    if d.DwmGetWindowAttribute(h,14,c.byref(cloaked),c.sizeof(cloaked)) or cloaked.value:finish(reason='target cloaked or composition unverified')
    if not u.GetWindowDisplayAffinity(h,c.byref(aff)):finish(reason='Windows did not verify capture permission for this window')
    if aff.value:finish(reason='Windows excludes or protects this window from capture')
    size=(r.right-r.left,r.bottom-r.top)
    if not (0<size[0]<=5000 and 0<size[1]<=3500 and size[0]*size[1]<=10_000_000):finish(reason='native window bounds outside supported size')
    
    g=c.windll.gdi32
    class BI(c.Structure):
     _fields_=[('sz',w.DWORD),('x',w.LONG),('y',w.LONG),('planes',w.WORD),('depth',w.WORD),('comp',w.DWORD),('image',w.DWORD),('xp',w.LONG),('yp',w.LONG),('used',w.DWORD),('important',w.DWORD)]
    g.CreateCompatibleDC.restype=c.c_void_p
    g.CreateDIBSection.restype=c.c_void_p
    g.SelectObject.restype=c.c_void_p
    g.SelectObject.argtypes=[c.c_void_p,c.c_void_p]
    g.DeleteObject.argtypes=[c.c_void_p]
    g.DeleteDC.argtypes=[c.c_void_p]
    g.CreateDIBSection.argtypes=[c.c_void_p,c.POINTER(BI),w.UINT,c.POINTER(c.c_void_p),c.c_void_p,w.DWORD]
    u.PrintWindow.argtypes=[w.HWND,c.c_void_p,w.UINT]

    templates={}
    with np.load(Path(__file__).with_name('overlay-icon-templates.npz'),allow_pickle=False) as saved:
        for group in ('ghost','name','pen'):templates[group]=[saved[k] for k in saved.files if k.startswith(group)]
    unavailable={'ghost':'unavailable','nameplate':'unavailable','pen':'unavailable'}
    if app_region:
        class MI(c.Structure):
            _fields_=[('size',w.DWORD),('monitor',w.RECT),('work',w.RECT),('flags',w.DWORD)]
        u.MonitorFromPoint.argtypes=[w.POINT,w.DWORD];u.MonitorFromPoint.restype=c.c_void_p
        u.GetMonitorInfoW.argtypes=[c.c_void_p,c.POINTER(MI)]
        u.WindowFromPoint.argtypes=[w.POINT];u.WindowFromPoint.restype=w.HWND
        u.GetAncestor.argtypes=[w.HWND,w.UINT];u.GetAncestor.restype=w.HWND
        u.GetDC.argtypes=[w.HWND];u.GetDC.restype=c.c_void_p
        u.ReleaseDC.argtypes=[w.HWND,c.c_void_p]
        g.BitBlt.argtypes=[c.c_void_p,c.c_int,c.c_int,c.c_int,c.c_int,c.c_void_p,c.c_int,c.c_int,w.DWORD]
        scale=max(.75,min(2,(u.GetDpiForWindow(h) or 96)/96))
        raw=next((arg.split('=',1)[1] for arg in sys.argv[3:] if arg.startswith('--contentRect=')),None)
        try:
            contentRect=tuple(map(int,raw.split(','))) if raw else None
            if contentRect and len(contentRect)!=4:contentRect=None
        except ValueError:contentRect=None
        pos,content_relative=app_anchor(r.left,r.top,size[0],scale,contentRect,size[1])
        if content_relative:info['contentRect']=list(contentRect)
        monitor=u.MonitorFromPoint(w.POINT(*pos),0)
        m=MI();m.size=c.sizeof(m)
        sx,sy=pos[0]-round(70*scale),r.top+round(22*scale)
        ex,ey=pos[0]+round(70*scale),r.top+round(238*scale)
        info['expected']=[sx,sy,ex,ey]
        if not monitor or not u.GetMonitorInfoW(monitor,c.byref(m)):finish(reason='expected region not on a verified monitor')
        # Bound fallback samples to the same app/monitor region. If a neighboring
        # window covers only one edge, try the longest clear band rather than
        # reading through the covering window. Never widen the strip.
        sx,sy=max(sx,m.monitor.left,r.left),max(sy,m.monitor.top,r.top)
        ex,ey=min(ex,m.monitor.right,r.right),min(ey,m.monitor.bottom,r.bottom)
        if ex-sx<round(90*scale) or ey-sy<round(112*scale):
            finish(reason='expected region crosses app or monitor bounds')
        def window_gate():
            after=w.RECT(); checked=w.DWORD(); protected=w.DWORD()
            u.GetWindowThreadProcessId(h,c.byref(checked))
            if checked.value!=owner:return 'app window ownership changed'
            if not u.IsWindowVisible(h) or u.IsIconic(h):return 'app window hidden or minimized'
            if not u.GetWindowRect(h,c.byref(after)) or (after.left,after.top,after.right,after.bottom)!=(r.left,r.top,r.right,r.bottom):
                return 'app window moved or resized during sampling'
            if (u.GetDpiForWindow(h) or 96)/96!=info['scale']:
                return 'app window moved or resized during sampling'
            if not u.GetWindowDisplayAffinity(h,c.byref(protected)) or protected.value:
                return 'app window capture permissions changed or could not be verified'
        def clear_band(top,bottom):
            xs=(sx+3,(sx+ex)//2,ex-4)
            ys=sorted({top+3,bottom-4,*range(top+4,bottom-3,max(8,round(14*scale)))})
            return all(u.GetAncestor(u.WindowFromPoint(w.POINT(x,y)),2)==h for y in ys for x in xs)
        blocked=window_gate()
        if blocked:finish(reason=blocked)
        method='ChatGPT app screen region'
        band=visible_band(sy,ey,max(8,round(16*scale)),round(112*scale),clear_band)
        if band is None:finish(reason='visibility check rejected: another window or overlay owns a crop test point')
        if band!=(sy,ey):
            sy,ey=band
            method='ChatGPT app visible band'
        sw,sh=ex-sx,ey-sy;bits=c.c_void_p()
        dc=g.CreateCompatibleDC(None); screen=u.GetDC(None)
        bi=BI(c.sizeof(BI),sw,-sh,1,32,0,0,0,0,0,0)
        bmp=g.CreateDIBSection(dc,c.byref(bi),0,c.byref(bits),None,0) if dc else None
        result=unavailable
        info['reason']='screen bitmap or device context unavailable'
        try:
            if bmp and screen:
                old=g.SelectObject(dc,bmp)
                try:
                    info['reason']='bounded screen capture failed'
                    if g.BitBlt(dc,0,0,sw,sh,screen,sx,sy,0x40CC0020):
                        blocked=window_gate()
                        if not blocked and not clear_band(sy,ey):
                            blocked='visibility check rejected: another window or overlay owns a crop test point'
                        if blocked:info['reason']=blocked
                        else:
                            crop=cv2.cvtColor(np.frombuffer(c.string_at(bits,sw*sh*4),np.uint8).reshape(sh,sw,4),cv2.COLOR_BGRA2GRAY)
                            sample=evaluate(crop,method,(sx,sy,ex,ey),expected_name=(pos[0]-sx,round(24*scale)))
                            result={**sample,'source':'desktop-app-region'}
                finally:
                    g.SelectObject(dc,old)
        finally:
            if screen:u.ReleaseDC(None,screen)
            if bmp:g.DeleteObject(bmp)
            if dc:g.DeleteDC(dc)
        finish(result)
    dc=g.CreateCompatibleDC(None)
    if not dc: finish(reason='native overlay bitmap could not be allocated')
    bits=c.c_void_p(); x,y=size
    bi=BI(c.sizeof(BI),x,-y,1,32,0,0,0,0,0,0)
    bmp=old=None
    try:
     bmp=g.CreateDIBSection(dc,c.byref(bi),0,c.byref(bits),None,0)
     if not bmp: finish(reason='native overlay bitmap could not be allocated')
     old=g.SelectObject(dc,bmp)
     if not old: finish(reason='native overlay bitmap could not be selected')
     c.memset(bits,0,x*y*4)
     if not u.PrintWindow(h,dc,2):finish(reason='native overlay PrintWindow failed')
     im=Image.frombytes('RGBA',size,c.string_at(bits,x*y*4),'raw','BGRA')
    
     gray=cv2.cvtColor(np.asarray(im),cv2.COLOR_RGBA2GRAY)
     ys,xs=np.where(gray>55)
     unavailable={'ghost':'unavailable','nameplate':'unavailable','pen':'unavailable'}
     if not len(xs):finish(reason='no rendered anchor in the native overlay')
     if xs.max()-xs.min()>300 or ys.max()-ys.min()>270:finish(reason='rendered native overlay region exceeds the allowed crop')
     # Do not search the display or retain a shot: limit matching to the small
     # nonblack mark in a print of the dedicated, already verified native overlay.
     cx0,cy0,cx1,cy1=map(int,(max(0,xs.min()-8),max(0,ys.min()-8),min(x,xs.max()+9),min(y,ys.max()+24)))
     actual=(r.left+cx0,r.top+cy0,r.left+cx1,r.top+cy1)
     info['expected']=list(actual)
     result=evaluate(gray[cy0:cy1,cx0:cx1],'native overlay crop',actual)
     if result['ghost']!='present' or result['nameplate']!='present':result['pen']='unavailable'

     if result['pen']!='present':
      result['source']='window-no-match'
      # Use only a compact, unique mark produced by this authorized overlay.
      _,_,marks,_=cv2.connectedComponentsWithStats((gray>55).astype(np.uint8))
      viable=[b for b in marks[1:] if b[4]>=32]
      largest=max(viable,key=lambda b:b[4],default=None)
      if largest is not None and len(viable)<=12 and largest[2]<=160 and largest[3]<=160:
       class MI(c.Structure):
        _fields_=[('size',w.DWORD),('monitor',w.RECT),('work',w.RECT),('flags',w.DWORD)]
       u.MonitorFromPoint.argtypes=[w.POINT,w.DWORD]
       u.MonitorFromPoint.restype=c.c_void_p
       u.GetMonitorInfoW.argtypes=[c.c_void_p,c.POINTER(MI)]
       u.GetDC.argtypes=[w.HWND];u.GetDC.restype=c.c_void_p
       u.ReleaseDC.argtypes=[w.HWND,c.c_void_p]
       g.BitBlt.argtypes=[c.c_void_p,c.c_int,c.c_int,c.c_int,c.c_int,c.c_void_p,c.c_int,c.c_int,w.DWORD]
       overlay=(r.left,r.top,r.right,r.bottom)
       pos=(r.left+int(largest[0]+largest[2]//2),r.top+int(largest[1]+largest[3]//2))
       monitor=u.MonitorFromPoint(w.POINT(*pos),0)
       m=MI();m.size=c.sizeof(m)
       if monitor and u.GetMonitorInfoW(monitor,c.byref(m)):
        mon=(m.monitor.left,m.monitor.top,m.monitor.right,m.monitor.bottom)
        dpi=u.GetDpiForWindow(h)
        box=clip_region(pos,overlay,mon,(dpi or 96)/96)
        if box:
         info['expected']=list(box)
         sx,sy,ex,ey=box; sw,sh=ex-sx,ey-sy
         sbits=c.c_void_p()
         b2=BI(c.sizeof(BI),sw,-sh,1,32,0,0,0,0,0,0)
         small=g.CreateDIBSection(dc,c.byref(b2),0,c.byref(sbits),None,0)
         screen=u.GetDC(None)
         if small and screen:
          old2=g.SelectObject(dc,small)
          try:
           observed=g.BitBlt(dc,0,0,sw,sh,screen,sx,sy,0x40CC0020)
           after=w.RECT(); pid2=w.DWORD(); aff2=w.DWORD()
           u.GetWindowThreadProcessId(h,c.byref(pid2))
           if (observed and pid2.value==owner and u.IsWindowVisible(h) and not u.IsIconic(h)
               and u.GetWindowRect(h,c.byref(after)) and (after.left,after.top,after.right,after.bottom)==overlay
               and u.GetWindowDisplayAffinity(h,c.byref(aff2)) and not aff2.value):
            sg=cv2.cvtColor(np.frombuffer(c.string_at(sbits,sw*sh*4),np.uint8).reshape(sh,sw,4),cv2.COLOR_BGRA2GRAY)
            result['source']='screen-region-no-match'
            small_result=evaluate(sg,'cursor-anchored screen region',(sx,sy,ex,ey),anchor=(pos[0]-sx,pos[1]-sy))
            if small_result['pen']=='present':
             result={**small_result,'source':'screen-region'}
          finally:
           g.SelectObject(dc,old2)
         if screen:u.ReleaseDC(None,screen)
         if small:g.DeleteObject(small)
     finish(result)
    finally:
     if old:g.SelectObject(dc,old)
     if bmp:g.DeleteObject(bmp)
     g.DeleteDC(dc)
