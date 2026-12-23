// Orthographic projection of static equirectangular images. No tile service or WebGL required.
const RAD = Math.PI / 180;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

async function texturePixels(uri) {
  const image = new Image();
  image.src = uri;
  await image.decode();
  const tile = document.createElement('canvas');
  tile.width = 2048;
  tile.height = 1024;
  const ctx = tile.getContext('2d');
  ctx.drawImage(image,0,0,tile.width,tile.height);
  return ctx.getImageData(0,0,tile.width,tile.height).data;
}

// Both the pin and graticules use the same view transform as the sphere.
function projected(view, lon, lat) {
  const d = (lon - view.lon)*RAD, a = lat*RAD;
  const east = Math.cos(a)*Math.sin(d), north = Math.sin(a), front = Math.cos(a)*Math.cos(d);
  const x = view.x + view.r*east;
  const y = view.y - view.r*(north*view.cos - front*view.sin);
  return {x,y, visible:front*view.cos + north*view.sin > 0};
}

function gridLines(ctx, view, cyan) {
  ctx.strokeStyle = cyan ? 'rgba(78,217,251,.44)' : 'rgba(189,231,255,.23)';
  ctx.lineWidth = cyan ? 1 : .75;
  ctx.beginPath();
  function line(fixed, start, end, parallel) {
    let connect = false;
    for (let t=start; t<=end; ++t) {
      const p = parallel ? projected(view,t,fixed) : projected(view,fixed,t);
      if (p.visible) {
        if (connect) ctx.lineTo(p.x,p.y);
        else ctx.moveTo(p.x,p.y);
      }
      connect = p.visible;
    }
  }
  const step = cyan ? 10 : 15;
  for (let lat=step-90;lat<90;lat+=step) line(lat,-180,180,true);
  for (let lon=-180;lon<180;lon+=step) line(lon,-90,90,false);
  ctx.stroke();
}

function paintEarth(ctx, view, textures, cyan, factor, moving) {
  const {width:w, height:h} = ctx.canvas;
  const {x,y,r,cos,sin,lon} = view;
  ctx.setTransform(factor,0,0,factor,0,0);
  const sky = ctx.createRadialGradient(x,y,0,x,y,r*1.27);
  sky.addColorStop(0,'#061424');
  sky.addColorStop(.78,cyan ? '#228faa' : '#2079d0');
  sky.addColorStop(.81,cyan ? '#0b394e' : '#082d59');
  sky.addColorStop(.88,'#030c1a');
  sky.addColorStop(1,'#01040a');
  ctx.fillStyle = sky;
  ctx.fillRect(0,0,w/factor,h/factor);
  let seed = 873;
  const random = () => ((seed = (1664525*seed + 1013904223) >>> 0) / 4294967296);
  for (let i=0; i<1200; ++i) {
    const size = .4 + 1.6*Math.pow(random(), 6);
    ctx.fillStyle = 'rgba(202,230,255,' + (.14 + random()*.67) + ')';
    ctx.fillRect(random()*w/factor, random()*h/factor, size,size);
  }

  // Intersect parallel viewing rays with the front hemisphere. Map the resulting
  // normals to latitude/longitude, then sample the two local texture layers.
  const [land,clouds] = textures;
  const raster = ctx.getImageData(0,0,w,h);
  const out = raster.data;
  const radius = r*factor, left = x*factor, top = y*factor;
  const lonOffset = lon / 360 + .5;
  // Bilinear sampling keeps the coastline smooth at rest. Use nearest while dragging.
  const sample = (pixels,k,dx,dy,right,below) => {
    const a = pixels[k] + (pixels[k+right]-pixels[k])*dx;
    const b = pixels[k+below] + (pixels[k+below+right]-pixels[k+below])*dx;
    return a + (b-a)*dy;
  };
  for (let j=0;j<h;j++) {
    const ny = (top-j-.5)/radius;
    const slice = 1-ny*ny;
    if (slice <= 0) continue;
    const span = radius*Math.sqrt(slice);
    const end = Math.min(w, Math.ceil(left+span));
    for (let i=Math.max(0,Math.floor(left-span));i<end;i++) {
      const nx = (i+.5-left)/radius;
      const z = Math.sqrt(Math.max(0, slice-nx*nx));
      const latitude = Math.asin(clamp(ny*cos+z*sin,-1,1));
      const u = lonOffset + Math.atan2(nx,z*cos-ny*sin)/(2*Math.PI);
      const tx = (u-Math.floor(u))*2048;
      const ty = clamp((.5-latitude/Math.PI)*1024,0,1023);
      const ix = Math.floor(tx), iy = Math.floor(ty);
      const offset = (iy*2048+ix)*4;
      const dx = tx-ix, dy = ty-iy, right = ix === 2047 ? -8188 : 4, below = iy === 1023 ? 0 : 8192;
      const red = moving ? land[offset] : sample(land,offset,dx,dy,right,below);
      const green = moving ? land[offset+1] : sample(land,offset+1,dx,dy,right,below);
      const blue = moving ? land[offset+2] : sample(land,offset+2,dx,dy,right,below);
      const sea = clamp((blue - red - 3)/32,0,1);
      const light = clamp(.78*z + .54*ny - .38*nx, 0, 1);
      const shade = .24 + light*.82;
      const haze = Math.pow(1-z,3);
      let rr,gg,bb;
      if (cyan) {
        const surface = (.24*red + .62*green + .14*blue);
        const relief = (1-sea)*(.43 + surface/285)*shade;
        rr = 1 + 83*relief;
        gg = 10 + 210*relief + 15*sea*light;
        bb = 21 + 191*relief + 23*sea*light;
      } else {
        const cover = (moving ? clouds[offset] : sample(clouds,offset,dx,dy,right,below))/255*.78;
        const glint = Math.pow(Math.max(0,.94*z+.26*ny-.22*nx),19)*sea;
        const lightLand = 1.05 - .05*sea;
        rr = (red*lightLand + 8*sea)*(1-cover) + 245*cover + 16*glint;
        gg = (green*lightLand*1.12 + 39*sea)*(1-cover) + 253*cover + 47*glint;
        bb = (blue*1.14 + 70*sea)*(1-cover) + 255*cover + 70*glint;
        rr *= shade; gg *= shade; bb *= shade;
      }
      const at = (j*w+i)*4;
      out[at] = rr + haze*110;
      out[at+1] = gg + haze*190 + 7;
      out[at+2] = bb + haze*245 + 11;
    }
  }
  ctx.putImageData(raster,0,0);
  gridLines(ctx,view,cyan);
  ctx.beginPath();
  ctx.arc(x,y,r,0,Math.PI*2);
  ctx.strokeStyle = cyan ? '#75eaff' : '#a5ddff';
  ctx.lineWidth = 1.55;
  ctx.stroke();
}

function mountGlobe($, sources) {
  const board = $('.board'), space = $('.space'), canvas = $('.globe'), pin = $('.locator');
  const world = $('.world-view'), local = $('.region-view');
  const satellite = $('.textures button:first-child'), monitor = $('.textures button:last-child');
  const [plus,minus,home] = $('.camera').querySelectorAll('button');
  const ctx = canvas.getContext('2d',{alpha:false,willReadFrequently:true});
  const origin = {lon:141,lat:9,zoom:1};
  const camera = {...origin};
  let view, textures, current, drag, frame;
  let active = false, disposed = false, cyan = false;
  const wrap = x => ((x+180)%360 + 360)%360-180;

  function position() {
    if (!view || !current) return;
    const p = projected(view, ...current.center);
    pin.hidden = !p.visible || p.x<8 || p.y<8 || p.x>view.width-8 || p.y>view.height-8;
    pin.style.left = p.x+'px';
    pin.style.top = p.y+'px';
    pin.classList.toggle('west', p.x>view.width*.54);
    pin.classList.toggle('south', p.y<95);
  }

  function renderFrame() {
    if (!active || disposed) return;
    const width = space.clientWidth, height = space.clientHeight;
    if (!width || !height) return;
    const radius = Math.min(width*.523, height*.714);
    const r = radius*camera.zoom;
    const y = height*.5 + radius*.46*clamp((camera.zoom-.6)/.4,0,1);
    view = {...camera,width,height,x:width*.5,y,r,
            cos:Math.cos(camera.lat*RAD),sin:Math.sin(camera.lat*RAD)};
    // Limit CPU and memory on large displays. Redraw only on user input or resize.
    const maxPixels = drag ? 145000 : 1200000;
    const factor = Math.min(window.devicePixelRatio || 1, Math.sqrt(maxPixels/(width*height)));
    canvas.width = Math.round(width*factor);
    canvas.height = Math.round(height*factor);
    paintEarth(ctx,view,textures,cyan,factor,Boolean(drag));
    position();
  }
  function schedule() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(renderFrame);
  }
  function switchView(useWorld) {
    active = useWorld && Boolean(textures);
    board.dataset.view = active ? 'globe' : 'korea';
    world.setAttribute('aria-pressed',String(active));
    local.setAttribute('aria-pressed',String(!active));
    $('.tip').hidden = true;
    drag = null;
    if (active) schedule();
  }
  let preferLocal = false;
  world.onclick = () => {preferLocal = false; switchView(true);};
  local.onclick = () => {preferLocal = true; switchView(false);};
  pin.onclick = $('.inset').onclick = () => {switchView(false); local.focus({preventScroll:true});};
  function styleGrid(toggle) {
    cyan = toggle;
    satellite.setAttribute('aria-pressed',String(!cyan));
    monitor.setAttribute('aria-pressed',String(cyan));
    schedule();
  }
  satellite.onclick = () => styleGrid(false);
  monitor.onclick = () => styleGrid(true);
  function zoom(d) {
    camera.zoom = clamp(Math.round((camera.zoom+d)*10)/10,.6,1.8);
    plus.disabled = camera.zoom>=1.8;
    minus.disabled = camera.zoom<=.6;
    schedule();
  }
  plus.onclick = () => zoom(.2);
  minus.onclick = () => zoom(-.2);
  home.onclick = () => { Object.assign(camera,origin); zoom(0); };
  canvas.onpointerdown = e => {
    if (!e.isPrimary || e.button !== 0 || !view) return;
    canvas.setPointerCapture(e.pointerId);
    drag = {id:e.pointerId,x:e.clientX,y:e.clientY,lon:camera.lon,lat:camera.lat};
  };
  canvas.onpointermove = e => {
    if (!drag || e.pointerId !== drag.id) return;
    const scale = 1/(RAD*view.r);
    camera.lon = wrap(drag.lon - (e.clientX-drag.x)*scale);
    camera.lat = clamp(drag.lat + (e.clientY-drag.y)*scale,-85,85);
    schedule();
  };
  canvas.onlostpointercapture = () => {drag = null; schedule();};
  canvas.onkeydown = e => {
    if (e.key === 'Home') home.onclick();
    else if (['-', '+', '='].includes(e.key)) zoom(e.key === '-' ? -.2 : .2);
    else if (e.key === 'ArrowLeft') camera.lon = wrap(camera.lon-8);
    else if (e.key === 'ArrowRight') camera.lon = wrap(camera.lon+8);
    else if (e.key === 'ArrowUp') camera.lat = Math.min(85,camera.lat+6);
    else if (e.key === 'ArrowDown') camera.lat = Math.max(-85,camera.lat-6);
    else return;
    e.preventDefault();
    schedule();
  };
  const observer = new ResizeObserver(schedule);
  observer.observe(space);
  world.disabled = true;
  switchView(false);
  if (ctx && sources.length === 2) {
    Promise.all(sources.map(texturePixels)).then(pixels => {
      if (disposed) return;
      textures = pixels;
      world.disabled = false;
      if (!preferLocal) switchView(true);
    }).catch(() => { world.title = '배경을 읽을 수 없어 국내 지도를 표시합니다.'; });
  } else {
    world.title = '배경을 사용할 수 없어 국내 지도를 표시합니다.';
  }
  return {
    locate(place, reading) {
      current = place;
      $('.callout b').textContent = place.name;
      $('.callout span').textContent = reading;
      pin.setAttribute('aria-label',place.name + ' ' + reading + ' 국내 지도 열기');
      position();
      if (active && pin.hidden) home.onclick();
    },
    destroy() {
      disposed = true;
      cancelAnimationFrame(frame);
      observer.disconnect();
      textures = null;
    }
  };
}
