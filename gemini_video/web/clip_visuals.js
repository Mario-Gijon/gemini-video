/* Clips visualizations. All source labels enter the DOM as text nodes. */
const ClipVisuals = (() => {
  const NS = 'http://www.w3.org/2000/svg';
  const physical = r => r && (r.basis === 'observed' || r.basis === 'estimated');
  const present = (...xs) => xs.every(x => x !== null && x !== undefined);
  const rows = (d, key) => Array.isArray(d[key]) ? d[key] : [];
  const index = list => new Map(list.map(r => [r.id, r]));
  const names = {
    V01:'Balón en el tiempo', V02:'Mapa de pases', V03:'Red de pases', V04:'Distancia de pase',
    V05:'Posición táctica', V06:'Movimientos sin balón', V07:'Línea de tiempo', V08:'Densidad de acciones',
    V09:'Progresión territorial', V10:'Remates', V11:'Espacios libres', V12:'Superioridad visible',
    V13:'Estructuras tácticas', V14:'Decisiones', V15:'Relaciones interpretativas', V16:'Evidencias',
    V17:'Eventos y cobertura', V18:'Posesión'
  };
  const groups = [
    ['Juego y balón',['V01','V02','V03','V04','V09','V10']],
    ['Posición y espacio',['V05','V06','V08','V11','V12','V13']],
    ['Lectura y evidencia',['V07','V14','V15','V16','V17','V18']]
  ];
  const descriptions = {
    V01:'Muestras temporales del balón. El marcador muestra una muestra registrada, sin interpolación.',
    V02:'Extremos de pases con equipo y resultado conocidos. Las líneas indican desplazamiento entre extremos.',
    V03:'Conexiones entre IDs de jugadores. La disposición es una red abstracta, sin posiciones de campo.',
    V04:'Distancia recta entre extremos según las dimensiones declaradas. No mide la trayectoria recorrida.',
    V05:'Posiciones registradas en una instantánea. Los jugadores sin posición quedan fuera.',
    V06:'Extremos del movimiento sin balón registrado. La línea discontinua une los extremos.',
    V07:'Eventos ordenados por tiempo del archivo, con su descripción y base.',
    V08:'Recuento de eventos ubicados en celdas del campo. Describe la muestra disponible.',
    V09:'Muestras de balón con dirección de ataque conocida. El orden temporal no demuestra una trayectoria.',
    V10:'Origen y resultado registrados. El destino aparece solo cuando se conoce.',
    V11:'Regiones aproximadas identificadas como libres durante el intervalo indicado.',
    V12:'Jugadores visibles dentro de una región coincidente con una instantánea. Los recuentos se limitan a esa muestra.',
    V13:'Agrupaciones declaradas sobre una instantánea coincidente. La etiqueta identifica la estructura y su fase cuando se conocen.',
    V14:'Acción declarada y alternativa hipotética para el evento indicado.',
    V15:'Relación interpretativa entre eventos. No demuestra causalidad.',
    V16:'Intervalos y observaciones de evidencia. Selecciona un intervalo para navegar al vídeo.',
    V17:'Recuento de eventos observados en la muestra. La cobertura depende de lo comunicado.',
    V18:'Intervalos de posesión declarados. Los huecos y equipos desconocidos permanecen sin asignar.'
  };
  const basisNames = {observed:'Observado', estimated:'Estimado', interpreted:'Interpretativo', hypothetical:'Hipotético'};
  const outcomeNames = {successful:'Completado', unsuccessful:'No completado', unknown:'Resultado desconocido'};
  const palette = ['#b99aff','#55d9c0','#ffbe72','#82baff','#f39acb','#d3d982'];
  const inRegion = (p, r) => p.x >= r.start.x && p.x <= r.end.x && p.y >= r.start.y && p.y <= r.end.y;
  function build(d, flags, duration, scope=null) {
    const teams = index(rows(d,'teams')), players = index(rows(d,'players')), events = index(rows(d,'events'));
    const types = index(rows(d,'event_types'));
    const data = Object.fromEntries(Object.keys(names).map(k => [k,[]])), truncated=new Set();
    const add = (key, r, time, end, team, ids = [], extra = {}) => {
      if (!Number.isFinite(time)) return;
      data[key].push({id:r.id, time, end, team, ids:ids.filter(Boolean), basis:r.basis, r, ...extra});
    };
    const eventTime = r => events.get(r.event_id)?.time_s;
    const playerTeam = id => players.get(id)?.team_id;
    const eventIds = new Map();
    for (const p of rows(d,'passes').filter(physical)) {
      const ids = [p.from_player_id,p.to_player_id].filter(Boolean);
      eventIds.set(p.event_id,[...(eventIds.get(p.event_id)||[]),...ids]);
    }
    for (const s of rows(d,'shots').filter(physical)) if (s.player_id) eventIds.set(s.event_id,[...(eventIds.get(s.event_id)||[]),s.player_id]);
    const linkedIds = ids => [...new Set(ids.flatMap(id=>eventIds.get(id)||[]))];
    const linkedTeam = ids => {
      const ts=ids.map(id=>events.get(id)?.team_id);
      return ts.length && ts.every(t=>t && t===ts[0]) ? ts[0] : null;
    };
    const ball = rows(d,'ball_positions').filter(physical);
    if (new Set(ball.map(b=>b.time_s)).size >= 2)
      for (const b of ball) add('V01',b,b.time_s,null,b.team_id);
    for (const p of rows(d,'passes').filter(physical)) {
      const ids = [p.from_player_id,p.to_player_id];
      if (present(p.start,p.end,p.team_id,p.outcome) && p.outcome !== 'unknown')
        add('V02',p,eventTime(p),null,p.team_id,ids);
      if (present(p.from_player_id,p.to_player_id,p.team_id))
        add('V03',p,eventTime(p),null,p.team_id,ids);
      if (present(p.start,p.end) && ['known','assumed'].includes(d.coordinate_system?.scale))
        add('V04',p,eventTime(p),null,p.team_id,ids);
    }
    const snaps = rows(d,'player_snapshots').filter(physical);
    const snapshotIds=new Map(snaps.map(s=>[s,new Set(s.players.map(p=>p.player_id))]));
    for (const s of snaps) {
      const ids = s.players.map(p=>p.player_id);
      if (ids.some(id=>teams.has(playerTeam(id)))) add('V05',s,s.time_s,null,null,ids);
    }
    const spaces=rows(d,'spaces').filter(physical);
    if(flags?.V12) superiority: for (const s of snaps) {
      if(scope && (s.time_s<scope.from || s.time_s>scope.to)) continue;
      for (const z of spaces) {
        if (z.start_s > s.time_s || z.end_s < s.time_s) continue;
        const visible = s.players.filter(p=>inRegion(p.point,z.region) && teams.has(playerTeam(p.player_id)));
        const counts = new Map();
        for (const p of visible) { const t=playerTeam(p.player_id); counts.set(t,(counts.get(t)||0)+1); }
        if (counts.size >= 2 && new Set(counts.values()).size > 1) {
          if(data.V12.length>=2000){truncated.add('V12');break superiority;}
          add('V12',z,s.time_s,null,null,visible.map(p=>p.player_id),{snap:s,counts:[...counts]});
        }
      }
    }
    for (const m of rows(d,'movements').filter(physical))
      if (m.kind === 'off_ball' && present(m.start,m.end)) add('V06',m,m.start_s,m.end_s,playerTeam(m.player_id),[m.player_id]);
    for (const e of rows(d,'events')) {
      const ids=eventIds.get(e.id)||[];
      add('V07',e,e.time_s,e.end_s,e.team_id,ids);
      if (physical(e) && e.location) add('V08',e,e.time_s,null,e.team_id,ids);
      if (e.basis === 'observed') add('V17',e,e.time_s,null,e.team_id,ids);
    }
    const directed = ball.filter(b=>['increasing_x','decreasing_x'].includes(teams.get(b.team_id)?.attack_direction));
    const times=new Map();
    for(const b of directed) {if(!times.has(b.team_id))times.set(b.team_id,new Set());times.get(b.team_id).add(b.time_s);}
    for (const b of directed) if (times.get(b.team_id).size>=2) add('V09',b,b.time_s,null,b.team_id);
    for (const s of rows(d,'shots').filter(physical))
      if (present(s.origin,s.result)) add('V10',s,eventTime(s),null,s.team_id,[s.player_id]);
    for (const z of rows(d,'spaces').filter(physical))
      if (z.kind === 'free' && z.region) add('V11',z,z.start_s,z.end_s,z.team_id);
    if(flags?.V13) structures: for (const t of rows(d,'tactical_structures')) {
      if (t.basis === 'hypothetical') continue;
      const ids=t.groups.flatMap(g=>g.player_ids);
      if (ids.length < 2) continue;
      for (const s of snaps) if ((!scope || s.time_s>=scope.from && s.time_s<=scope.to) &&
        s.time_s>=t.start_s && s.time_s<=t.end_s && ids.every(id=>snapshotIds.get(s).has(id))) {
        if(data.V13.length>=2000){truncated.add('V13');break structures;}
        add('V13',t,s.time_s,null,t.team_id,ids,{snap:s});
      }
    }
    for (const r of rows(d,'decisions')) add('V14',r,eventTime(r),null,playerTeam(r.player_id)||events.get(r.event_id)?.team_id,[r.player_id]);
    for (const r of rows(d,'causal_relations')) {
      const a=events.get(r.from_event_id), b=events.get(r.to_event_id);
      if (a && b && a.id!==b.id) {
        const ids=[a.id,b.id];add('V15',r,a.time_s,b.time_s,linkedTeam(ids),linkedIds(ids),{a,b});
      }
    }
    for (const r of rows(d,'evidence')) {
      const ids=r.event_ids||[];add('V16',r,r.start_s,r.end_s,linkedTeam(ids),linkedIds(ids));
    }
    for (const r of rows(d,'possession_intervals')) if (physical(r))
      add('V18',r,r.start_s,r.end_s,r.team_id);
    let extent = 0;
    for (const key of ['events','possession_intervals','ball_positions','player_snapshots','movements',
      'spaces','tactical_structures','evidence']) for(const r of rows(d,key))
      extent=Math.max(extent,r.time_s||0,r.start_s||0,r.end_s||0);
    const limits = [duration,d.metadata?.duration_s].filter(Number.isFinite);
    const declared = limits.length ? Math.min(...limits) : null;
    const limit=Number.isFinite(declared) ? declared : extent;
    for (const key of Object.keys(data)) {
      data[key].sort((a,b)=>a.time-b.time || a.id.localeCompare(b.id));
      if (!flags?.[key]) data[key]=[];
    }
    return {d, flags, data, teams, players, events, types, limit, truncated, declared:Number.isFinite(declared)};
  }
  function filterRecords(list, f, key) {
    if(f.team && f.player && f.playerTeams.get(f.player) && f.playerTeams.get(f.player)!==f.team) return [];
    return list.filter(r=>{
      const end=Number.isFinite(r.end)?r.end:r.time;
      const lo=Math.min(r.time,end), hi=Math.max(r.time,end);
      if (hi < f.from || lo > f.to) return false;
      if (f.team && r.team!==f.team) {
        if (!(key==='V05' && r.ids.length) && !(key==='V12' && r.snap?.players.some(p=>r.ids.includes(p.player_id)))) return false;
      }
      if (f.team && (key==='V05' || key==='V12') && !r.ids.some(id=>f.playerTeams.get(id)===f.team)) return false;
      if (f.player && !r.ids.includes(f.player)) return false;
      return true;
    });
  }
  function pitchGeometry(coord) {
    const ratio = coord?.length_m && coord?.width_m ? coord.length_m/coord.width_m : 105/68;
    const w=Math.min(650,390*ratio), h=w/ratio;
    const x=(760-w)/2, y=24+(390-h)/2;
    const xmax=coord?.system==='metres'?coord.length_m:100, ymax=coord?.system==='metres'?coord.width_m:100;
    return {x,y,w,h,xmax,ymax, point:p=>[x+w*p.x/xmax,y+h*p.y/ymax]};
  }
  const api = {names,groups,descriptions,basisNames,build,filterRecords,pitchGeometry};
  if (typeof document === 'undefined') return api;
  function html(tag, cls, value) {
    const n=document.createElement(tag); if (cls) n.className=cls;
    if (value !== undefined) n.textContent=String(value); return n;
  }
  function svg(tag, attrs={}, value) {
    const n=document.createElementNS(NS,tag);
    for (const [k,v] of Object.entries(attrs)) if (v !== undefined && v !== null) n.setAttribute(k,String(v));
    if (value !== undefined) n.textContent=String(value); return n;
  }
  const append = (parent,tag,attrs,value) => {const n=svg(tag,attrs,value); parent.append(n); return n;};
  const label = (root,x,y,value,opts={}) => append(root,'text',{x,y,fill:'#d9d4e9','font-size':14,'font-family':'system-ui, sans-serif',...opts},value);
  const line = (root,x1,y1,x2,y2,attrs={}) => append(root,'line',{x1,y1,x2,y2,stroke:'#716587','stroke-width':1,...attrs});
  const rect = (root,x,y,width,height,attrs={}) => append(root,'rect',{x,y,width,height,...attrs});
  const circle = (root,x,y,r,attrs={}) => append(root,'circle',{cx:x,cy:y,r,...attrs});
  const fmt = n => Number(n.toFixed(2)).toString();
  const time = n => {
    const us=Math.round(n*1000000), m=Math.floor(us/60000000), s=Math.floor(us/1000000)%60, fraction=us%1000000;
    return m+':'+String(s).padStart(2,'0')+(fraction?'.'+String(fraction).padStart(6,'0').replace(/0+$/,''):'');
  };
  function color(model,id) {
    const i=[...model.teams.keys()].indexOf(id); return i<0?'#aaa4b9':palette[i%palette.length];
  }
  function teamName(m,id) { return m.teams.get(id)?.name || 'Equipo desconocido'; }
  function playerName(m,id) {
    const p=m.players.get(id); return p ? (p.name || (present(p.jersey)?'#'+p.jersey:p.id)) : 'Jugador desconocido';
  }
  function playerLabel(m,id) {const name=playerName(m,id);return name===id?name:name+' ['+id+']';}
  function eventName(m,e) { return m.types.get(e?.type_id)?.label || 'Evento'; }
  function baseSVG(title, height=500) {
      const root=svg('svg',{xmlns:NS,viewBox:'0 0 760 '+height,role:'group','aria-label':title, 'class':'tac-svg'});
      rect(root,0,0,'100%','100%',{fill:'#181622'});
      return root;
  }
  function pitch(root,m) {
    const g=pitchGeometry(m.d.coordinate_system), {x,y,w,h}=g;
    rect(root,x,y,w,h,{rx:7,fill:'#27243a',stroke:'#706582','stroke-width':1.5});
    for (let i=0;i<10;i+=2) rect(root,x+w*i/10,y,w/10,h,{fill:'#302942'});
    const ink={stroke:'#897d9e','stroke-width':1.5,fill:'none'};
    line(root,x+w/2,y,x+w/2,y+h,ink);
    circle(root,x+w/2,y+h/2,h*.135,ink); circle(root,x+w/2,y+h/2,2.4,{fill:'#9baab4'});
    for (const right of [false,true]) {
      const edge=right?x+w:x, sign=right?-1:1;
      rect(root,right?edge-w*.157:edge,y+h*.205,w*.157,h*.59,ink);
      rect(root,right?edge-w*.052:edge,y+h*.365,w*.052,h*.27,ink);
      circle(root,edge+sign*w*.105,y+h/2,2.2,{fill:'#9baab4'});
      rect(root,right?edge:edge-5,y+h*.425,5,h*.15,{fill:'none',stroke:'#897d9e','stroke-width':1.5});
    }
    const metres=m.d.coordinate_system?.system==='metres', unit=metres?'m':'%';
    for (const f of [0,.5,1]) {
      label(root,x+w*f,y+h+23,fmt(g.xmax*f),{'text-anchor':'middle','font-size':12,fill:'#a9a4bb'});
      label(root,x-9,y+h*f+4,fmt(g.ymax*f),{'text-anchor':'end','font-size':12,fill:'#a9a4bb'});
    }
    label(root,x+w/2,y+h+43,'X ('+unit+')',{'text-anchor':'middle','font-size':12,fill:'#bcb3d1'});
    label(root,x-9,y-9,'Y ('+unit+')',{'text-anchor':'end','font-size':12,fill:'#bcb3d1'});
    return g;
  }
  function mark(root, tag, attrs, title, action) {
    const n=append(root,tag,attrs);
    append(n,'title',{},title);
    if (action) {
      n.setAttribute('tabindex','0'); n.setAttribute('role','button'); n.setAttribute('aria-label',title);
      n.addEventListener('click',action);
      n.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();action();}});
    }
    return n;
  }
  function dot(root,xy,c,title,action,estimated=false,r=7) {
    circle(root,xy[0],xy[1],r+4,{fill:c,'fill-opacity':.16});
    return mark(root,'circle',{cx:xy[0],cy:xy[1],r,fill:c,stroke:estimated?'#f0e9ff':'#181421',
      'stroke-width':estimated?2:1.6,'stroke-dasharray':estimated?'3 2':null},title,action);
  }
  function segment(root,a,b,c,dash=true) {
    line(root,a[0],a[1],b[0],b[1],{stroke:c,'stroke-width':2.5,'stroke-dasharray':dash?'6 5':null});
    circle(root,a[0],a[1],3,{fill:c});
    circle(root,b[0],b[1],4,{fill:'none',stroke:c,'stroke-width':2});
  }
  function rowTitle(m,r) {
    return time(r.time)+' · '+(basisNames[r.basis]||'')+(r.team?' · '+teamName(m,r.team):'');
  }
  function describe(m,key,r) {
    const v=r.r, prefix=rowTitle(m,r);
    if (key==='V07'||key==='V17') return prefix+' · '+eventName(m,v)+' · '+v.description;
    if (key==='V02'||key==='V03'||key==='V04') return prefix+' · '+
      (v.from_player_id||v.to_player_id ? (v.from_player_id?playerLabel(m,v.from_player_id):'Jugador desconocido')+' → '+
        (v.to_player_id?playerLabel(m,v.to_player_id):'Jugador desconocido') : v.id)+
      (v.outcome?' · '+outcomeNames[v.outcome]:'');
    if (key==='V10') return prefix+' · '+v.result;
    if (key==='V14') return prefix+' · '+v.actual+' / '+v.alternative;
    if (key==='V15') return prefix+' · '+v.relation;
    if (key==='V16') return prefix+' · '+v.observation;
    if (key==='V13') return prefix+' · '+(v.label||v.groups.map(g=>g.label).join(', '));
    if (key==='V11') return prefix+' · Espacio libre';
    if (key==='V12') return prefix+' · '+r.counts.map(([id,n])=>teamName(m,id)+': '+n).join(' / ');
    if (key==='V06') return prefix+' · '+playerName(m,v.player_id);
    if (key==='V18') return prefix+' · '+teamName(m,r.team);
    if (key==='V01'||key==='V09') return prefix+' · X '+fmt(v.point.x)+' · Y '+fmt(v.point.y)+' '+(m.d.coordinate_system?.system==='metres'?'m':'%');
    return prefix+' · '+r.id;
  }
  function textLines(root,x,y,value,max=42,opts={}) {
    const words=String(value).split(/\s+/), lines=[]; let current='';
    for (let word of words) {
      while (word.length>max) { if(current){lines.push(current);current='';} lines.push(word.slice(0,max));word=word.slice(max); }
      if (current && (current+' '+word).length>max) {lines.push(current);current=word;} else current+=(current?' ':'')+word;
    }
    if(current) lines.push(current);
    if(lines.length>3) { lines.length=3; lines[2]=lines[2].slice(0,max-1)+'…'; }
    lines.forEach((v,i)=>label(root,x,y+i*19,v,opts));
  }
  function draw(model,key,list,selected,activate,categoryPage=0) {
    const m=model, root=baseSVG(names[key]), g=pitchGeometry(m.d.coordinate_system);
    const selectMark = r=>()=>activate(r);
    const markDot=(r,point,c=color(m,r.team),radius=7)=>{
      const xy=g.point(point);
      if(r===selected) circle(root,xy[0],xy[1],radius+5,{fill:'none',stroke:'#f1e8ff','stroke-width':1.5});
      return dot(root,xy,c,describe(m,key,r),selectMark(r),r.basis==='estimated',radius);
    };
    const field = () => pitch(root,m);
    const region = (r,c,active=false) => {
      const a=g.point(r.start), b=g.point(r.end);
      return rect(root,a[0],a[1],b[0]-a[0],b[1]-a[1],{rx:3,fill:c,'fill-opacity':active ? .27 : .14,stroke:c,'stroke-width':active?3:2,'stroke-dasharray':'6 4'});
    };
    if (['V01','V02','V05','V06','V08','V09','V10','V11','V12','V13'].includes(key)) field();
    if (key==='V01') {
      if(list.length) { const r=list.find(x=>x===selected)||list[0]; markDot(r,r.r.point,'#f8e9ae',10);
        label(root,380,483,'Muestra '+time(r.time)+' · '+basisNames[r.basis],{'text-anchor':'middle',fill:'#e5d8ff'}); }
    }
    if (key==='V02'||key==='V06'||key==='V10') for (const r of list) {
      const v=r.r, c=color(m,r.team);
      if(key==='V10') {
        if(v.destination) segment(root,g.point(v.origin),g.point(v.destination),c);
        markDot(r,v.origin,c,8);
        const xy=g.point(v.origin);
        const right=xy[0]>g.x+g.w*.8;
        label(root,xy[0]+(right?-10:10),xy[1]-9,v.result.slice(0,20),{'font-size':13,fill:'#fff','text-anchor':right?'end':'start'});
      } else {
        segment(root,g.point(v.start),g.point(v.end),c,key==='V06'||v.outcome==='unsuccessful');
        markDot(r,v.end,c,6);
      }
    }
    if (key==='V05'||key==='V12'||key==='V13') {
      const r=list.find(x=>x===selected)||list[0];
      if(r) {
        const snap=key==='V05'?r.r:r.snap;
        if(key==='V12') region(r.r.region,'#e1b4ff',true);
        for(const p of snap.players) {
          const team=m.players.get(p.player_id)?.team_id;
          if(key==='V05' && m.filter.team && team!==m.filter.team) continue;
          if(key==='V05' && m.filter.player && p.player_id!==m.filter.player) continue;
          const xy=g.point(p.point), c=color(m,team);
          if(key==='V13') {
            const group=r.r.groups.findIndex(v=>v.player_ids.includes(p.player_id));
            if(group<0) continue;
            circle(root,xy[0],xy[1],13,{fill:'none',stroke:palette[(group+2)%palette.length],'stroke-width':2,'stroke-dasharray':'3 2'});
          }
          if(key==='V12' && !r.ids.includes(p.player_id)) continue;
          dot(root,xy,c,playerName(m,p.player_id)+' · '+basisNames[snap.basis],selectMark(r),snap.basis==='estimated',8);
          const right=xy[0]>g.x+g.w*.8;
          label(root,xy[0]+(right?-11:11),xy[1]-8,playerName(m,p.player_id).slice(0,18),{'font-size':12,fill:'#fff','text-anchor':right?'end':'start'});
        }
        label(root,380,483,'Instantánea '+time(snap.time_s),{'text-anchor':'middle',fill:'#e5d8ff'});
      }
    }
    if (key==='V08') {
      const cols=6, rows=4, bins=Array.from({length:cols*rows},()=>[]);
      for(const r of list) {const p=r.r.location;const x=Math.min(cols-1,Math.floor(p.x/g.xmax*cols)),y=Math.min(rows-1,Math.floor(p.y/g.ymax*rows));bins[y*cols+x].push(r);}
      const max=Math.max(1,...bins.map(b=>b.length));
      bins.forEach((bin,i)=>{const n=bin.length;if(!n)return;const x=g.x+(i%cols)*g.w/cols,y=g.y+Math.floor(i/cols)*g.h/rows;
        mark(root,'rect',{x:x+1,y:y+1,width:g.w/cols-2,height:g.h/rows-2,rx:4,fill:'#c099ff','fill-opacity':.18+.65*n/max},n+' eventos en la celda',selectMark(bin[0]));
        label(root,x+g.w/cols/2,y+g.h/rows/2+5,n,{'text-anchor':'middle',fill:'#fff','font-weight':700});
      });
      label(root,380,483,'Eventos registrados por celda · cuadrícula 6 × 4',{'text-anchor':'middle'});
    }
    if (key==='V09') {
      root.setAttribute('viewBox','0 0 760 715');
      for(const r of list) markDot(r,r.r.point,color(m,r.team),7);
      label(root,380,483,'Muestras temporales · '+list.length+' registros',{'text-anchor':'middle'});
      const lo=Math.min(...list.map(r=>r.time)), hi=Math.max(...list.map(r=>r.time)), span=Math.max(hi-lo,.001);
      const px=t=>100+600*(t-lo)/span, py=p=>671-125*p/100;
      label(root,100,518,'Avance desde la propia línea de gol (%)',{'font-size':13});
      for(const f of [0,.5,1]) {
        line(root,100,py(f*100),700,py(f*100),{stroke:'#443c55','stroke-dasharray':'3 4'});
        label(root,88,py(f*100)+4,fmt(f*100),{'text-anchor':'end','font-size':12});
        label(root,100+600*f,689,fmt(lo+(hi-lo)*f),{'text-anchor':'middle','font-size':12});
      }
      label(root,400,710,'Tiempo del archivo (s)',{'text-anchor':'middle','font-size':12});
      for(const r of list) {
        const x=r.r.point.x/g.xmax*100, progress=m.teams.get(r.team)?.attack_direction==='increasing_x'?x:100-x;
        dot(root,[px(r.time),py(progress)],color(m,r.team),describe(m,key,r),selectMark(r),r.basis==='estimated',5);
      }
    }
    if (key==='V11') for(const r of list) {
      const n=region(r.r.region,color(m,r.team),r===selected);
      n.setAttribute('tabindex','0'); n.setAttribute('role','button'); n.setAttribute('aria-label',describe(m,key,r));
      append(n,'title',{},describe(m,key,r)); n.addEventListener('click',selectMark(r));
      n.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();activate(r);}});
    }
    if (key==='V03') {
      const counts=new Map(), ids=[...new Set(list.flatMap(r=>r.ids))];
      const compact=ids.length<=3;
      if(compact) root.setAttribute('viewBox','0 0 760 325');
      const center=compact?150:230;
      circle(root,380,center,compact?118:175,{fill:'none',stroke:'#373048','stroke-width':1,'stroke-dasharray':'4 6'});
      const coords=new Map(ids.map((id,i)=>[id,ids.length===1?[380,center]:
        ids.length===2?[200+i*360,center]:[380+245*Math.cos(2*Math.PI*i/ids.length-Math.PI/2),center+(compact?105:175)*Math.sin(2*Math.PI*i/ids.length-Math.PI/2)]]));
      for(const r of list) {const k=r.ids.join('|');if(!counts.has(k))counts.set(k,[]);counts.get(k).push(r);}
      for(const rs of counts.values()) {
        const r=rs[0],a=coords.get(r.ids[0]),b=coords.get(r.ids[1]); if(!a||!b)continue;
        if(r.ids[0]===r.ids[1]) mark(root,'circle',{cx:a[0]+12,cy:a[1]-10,r:11,fill:'none',
          stroke:color(m,r.team),'stroke-width':3},playerLabel(m,r.ids[0])+' · '+rs.length+' pases',selectMark(r));
        else {
          const c=color(m,r.team), dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy),ux=dx/len,uy=dy/len;
          mark(root,'line',{x1:a[0],y1:a[1],x2:b[0],y2:b[1],stroke:c,'stroke-width':Math.min(10,2+rs.length),'stroke-opacity':.7},
            playerName(m,r.ids[0])+' → '+playerName(m,r.ids[1])+' · '+rs.length+' pases',selectMark(r));
          const x=b[0]-ux*14,y=b[1]-uy*14;
          line(root,x,y,x-ux*9-uy*5,y-uy*9+ux*5,{stroke:c,'stroke-width':2});
          line(root,x,y,x-ux*9+uy*5,y-uy*9-ux*5,{stroke:c,'stroke-width':2});
        }
        if(rs.length>1) label(root,(a[0]+b[0])/2,(a[1]+b[1])/2-5,rs.length,{'text-anchor':'middle',fill:'#fff'});
      }
      for(const id of ids) {const p=coords.get(id),r=list.find(v=>v.ids.includes(id));
        dot(root,p,color(m,m.players.get(id)?.team_id),playerLabel(m,id),r?selectMark(r):null,false,10);
        label(root,p[0],p[1]+25,playerLabel(m,id).slice(0,24),{'text-anchor':'middle','font-size':12,fill:'#fff'});}
      label(root,380,compact?304:454,'Red de IDs · '+list.length+' pases mostrados',{'text-anchor':'middle'});
    }
    if (key==='V04') {
      const coord=m.d.coordinate_system;
      const distances=list.map(r=>{const a=r.r.start,b=r.r.end;return Math.hypot((a.x-b.x)*(coord.system==='metres'?1:coord.length_m/100),(a.y-b.y)*(coord.system==='metres'?1:coord.width_m/100));});
      const max=Math.max(1,...distances), height=Math.max(190,85+list.length*40);
      root.setAttribute('viewBox','0 0 760 '+height);
      label(root,190,17,'Distancia entre extremos (m)'); line(root,190,45,700,45);
      for(const f of [0,.5,1]) label(root,190+510*f,39,fmt(max*f),{'text-anchor':'middle','font-size':12});
      list.forEach((r,i)=>{const y=60+i*40; label(root,178,y+15,time(r.time)+' · '+(r.ids[0]?playerName(m,r.ids[0]).slice(0,13):r.id),{'text-anchor':'end','font-size':12});
        if(distances[i]===0) dot(root,[190,y+10],color(m,r.team),'0 m',selectMark(r),false,4);
        else mark(root,'rect',{x:190,y,width:510*distances[i]/max,height:21,rx:5,fill:color(m,r.team)},fmt(distances[i])+' m',selectMark(r));
        label(root,Math.min(706,195+510*distances[i]/max),y+15,fmt(distances[i]),{'font-size':12,fill:'#fff'});});
    }
    if (key==='V07'||key==='V16') {
      const height=Math.max(180,85+list.length*39); root.setAttribute('viewBox','0 0 760 '+height);
      const left=165,right=720, span=Math.max(m.limit,1), px=t=>left+(right-left)*t/span;
      label(root,left,18,'Tiempo del archivo (s)',{'font-size':13});
      for(const f of [0,.25,.5,.75,1]) {const x=px(m.limit*f);line(root,x,34,x,height-22,{stroke:'#423b53','stroke-dasharray':'3 4'});
        label(root,x,31,fmt(m.limit*f),{'text-anchor':'middle','font-size':11});}
      list.forEach((r,i)=>{const y=48+i*39;
        const title=key==='V07'?eventName(m,r.r):key==='V16'?'Evidencia '+r.id:teamName(m,r.team);
        label(root,left-10,y+15,title.slice(0,19),{'text-anchor':'end','font-size':12});
        const end=Number.isFinite(r.end)?r.end:r.time, x=px(Math.min(r.time,end)), w=Math.abs(px(end)-px(r.time));
        if(w>0) mark(root,'rect',{x,y,width:Math.max(3,w),height:21,rx:5,fill:color(m,r.team),'fill-opacity':r===selected?1:.75},describe(m,key,r),selectMark(r));
        else dot(root,[x,y+10],color(m,r.team),describe(m,key,r),selectMark(r),r.basis==='estimated',6);
      });
    }
    if (key==='V18') {
      root.setAttribute('viewBox','0 0 760 195');
      const left=65,right=715,span=m.limit||1,px=t=>left+(right-left)*t/span;
      label(root,left,27,'Tiempo del archivo (s)',{'font-size':13});
      const from=m.filter.from,to=m.filter.to;
      const gap=(a,b)=>{if(b>a)rect(root,px(a),57,px(b)-px(a),40,{fill:'#696476',rx:3});};
      let cursor=from;
      // Use all intervals to distinguish a filtered-out team from an unknown gap.
      const matchesSet=new Set(list);
      for(const r of m.data.V18) {
        const a=Math.max(from,r.time),b=Math.min(to,r.end);if(b<=a)continue;
        if(a>cursor)gap(cursor,a);
        const matches=matchesSet.has(r);
        const fill=r.team?color(m,r.team):'#696476';
        const n=rect(root,px(a),57,Math.max(1,px(b)-px(a)),40,{rx:3,fill,'fill-opacity':matches?1:.18,
          stroke:r.basis==='estimated'?'#f0e2ff':null,'stroke-dasharray':r.basis==='estimated'?'4 3':null});
        append(n,'title',{},describe(m,key,r));
        if(matches) {n.setAttribute('tabindex','0');n.setAttribute('role','button');n.setAttribute('aria-label',describe(m,key,r));
          n.addEventListener('click',selectMark(r));n.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();activate(r);}});}
        cursor=Math.max(cursor,b);
      }
      if(cursor<to)gap(cursor,to);
      for(const f of [0,.25,.5,.75,1]) {const t=m.limit*f,x=px(t);line(root,x,104,x,112);
        label(root,x,130,fmt(t),{'text-anchor':'middle','font-size':12});}
      label(root,380,165,'Gris · posesión desconocida o sin asignar',{'text-anchor':'middle','font-size':13});
    }
    if (key==='V17') {
      const counts=new Map();
      for(const r of list) {const id=r.r.type_id;counts.set(id,(counts.get(id)||0)+1);}
      const all=[...counts].sort((a,b)=>b[1]-a[1]), entries=all.slice(categoryPage*12,(categoryPage+1)*12);
      const max=Math.max(1,...all.map(x=>x[1]));
      const strip=55+entries.length*42, height=Math.max(180,strip+80);root.setAttribute('viewBox','0 0 760 '+height);
      label(root,210,20,'Eventos observados en la muestra (n)');
      entries.forEach(([id,n],i)=>{const y=36+i*42;label(root,196,y+16,m.types.get(id)?.label?.slice(0,22)||id,{'text-anchor':'end'});
        const r=list.find(v=>v.r.type_id===id);
        mark(root,'rect',{x:210,y,width:470*n/max,height:23,rx:5,fill:palette[0]},n+' eventos',selectMark(r));label(root,220+470*n/max,y+16,n,{fill:'#fff'});});
      label(root,65,strip+12,'Momentos con eventos observados (s)',{'font-size':13});
      line(root,65,strip+34,710,strip+34);
      const ticks=list.map(r=>{const x=65+645*r.time/(m.limit||1);return 'M'+x+' '+(strip+27)+'v14';}).join(' ');
      append(root,'path',{d:ticks,stroke:palette[0],'stroke-width':2,fill:'none'});
      label(root,65,strip+59,'0',{'font-size':12});
      label(root,710,strip+59,fmt(m.limit),{'text-anchor':'end','font-size':12});
    }
    if (key==='V14'||key==='V15') {
      const r=list.find(x=>x===selected)||list[0];
      if(r) {
        root.setAttribute('viewBox','0 0 760 315');
        const v=r.r, left=key==='V14'?v.actual:eventName(m,r.a)+' · '+time(r.a.time_s);
        const right=key==='V14'?v.alternative:eventName(m,r.b)+' · '+time(r.b.time_s);
        rect(root,20,28,345,135,{rx:12,fill:'#292338',stroke:'#66548a'});
        rect(root,395,28,345,135,{rx:12,fill:'#30243b',stroke:'#795b82'});
        label(root,36,51,key==='V14'?'ACCIÓN DECLARADA':'EVENTO DE ORIGEN',{'font-size':12,fill:'#c9afff','font-weight':700});
        label(root,411,51,key==='V14'?'ALTERNATIVA HIPOTÉTICA':'EVENTO RELACIONADO',{'font-size':12,fill:'#f2b5dc','font-weight':700});
        textLines(root,36,79,left,38);textLines(root,411,79,right,38);
        if(key==='V15') {line(root,240,190,520,190,{'stroke-dasharray':'5 5',stroke:'#b99aff','stroke-width':2});
          label(root,380,214,'Relación interpretativa',{'text-anchor':'middle',fill:'#cfb7ff'});textLines(root,36,242,v.relation,90);}
        else label(root,380,203,basisNames[r.basis]+' · '+time(r.time),{'text-anchor':'middle'});
      }
    }
    return root;
  }
  function serializeSVG(node) {
    if (!node || node.namespaceURI!==NS || node.localName!=='svg') return null;
    // Only the elements and presentation attributes produced by this renderer are exported.
    const tags=new Set(['svg','g','rect','circle','line','text','title','path']);
    const attrs=new Set(['xmlns','viewBox','x','y','x1','y1','x2','y2','cx','cy','r','rx','width','height',
      'fill','fill-opacity','stroke','stroke-width','stroke-dasharray','stroke-opacity','font-size',
      'font-family','font-weight','text-anchor','d']);
    function copy(n) {
      if(n.nodeType===3) return document.createTextNode(n.textContent);
      if(n.nodeType!==1 || n.namespaceURI!==NS || !tags.has(n.localName)) return null;
      const out=document.createElementNS(NS,n.localName);
      for(const a of n.attributes) if(attrs.has(a.name) && !a.value.includes('url(')) out.setAttribute(a.name,a.value);
      for(const child of n.childNodes) {const c=copy(child);if(c)out.append(c);}
      return out;
    }
    return new XMLSerializer().serializeToString(copy(node));
  }
  function button(text, cls, click) {
    const b=html('button',cls||'secondary',text);b.type='button';b.addEventListener('click',click);return b;
  }
  function selectField(parent,title,options,value,change) {
    const l=html('label','',title), s=html('select');
    for(const [id,name] of options) s.append(new Option(name,id));
    s.value=value; s.addEventListener('change',()=>change(s.value)); l.append(s);parent.append(l);return s;
  }
  function render(host,d,flags,options={}) {
    host.replaceChildren();
    const saved=options.saved || {};
    let model=build(d,flags,options.duration);
    const available=Object.keys(names).filter(k=>flags?.[k] && model.data[k].length);
    if(!available.length) {host.append(html('p','chart-note','No hay visualizaciones con evidencia suficiente.'));return null;}
    if(saved.filter) model=build(d,flags,options.duration,saved.filter);
    let key=available.includes(saved.key)?saved.key:available[0];
    const filter={team:'',player:'',from:0,to:model.limit,...(saved.filter||{})};
    const playerTeams=new Map([...model.players].map(([id,p])=>[id,p.team_id]));
    let selected=saved.selected||'', page=0, categoryPage=0, follow=true, playing=false, animation=null, started=0, offset=0;
    let currentSVG=null, currentList=[], selectedRecord=null, lastTime=options.currentTime?.()||0, expanded=false, dialog=null;
    const narrowQuery=window.matchMedia('(max-width: 560px)');
    let filtersOpen=!narrowQuery.matches;
    const resizeFilters=()=>{filtersOpen=!narrowQuery.matches;const panel=shell.querySelector('.tac-filter-panel');if(panel)panel.open=filtersOpen;};
    narrowQuery.addEventListener('change',resizeFilters);
    const shell=html('section','tac-workspace');host.append(shell);
    const head=html('div','tac-head'), intro=html('div');
    intro.append(html('div','tac-kicker','ANÁLISIS TÁCTICO'),html('h2','','Visualizaciones'));
    head.append(intro,html('span','tac-count',available.length+' / 18 disponibles'));shell.append(head);
    const nav=html('div','tac-nav');nav.setAttribute('aria-label','Grupos de visualizaciones');shell.append(nav);
    const tabs=html('div','tac-tabs');tabs.setAttribute('aria-label','Visualizaciones del grupo');shell.append(tabs);
    const body=html('div','tac-body');shell.append(body);
    const rootGroup=k=>groups.findIndex(g=>g[1].includes(k));
    let group=rootGroup(key);
    function save() {
      Object.assign(saved,{key,filter:{team:filter.team,player:filter.player,from:filter.from,to:filter.to},selected});
      if(shell.isConnected) shell.dispatchEvent(new CustomEvent('clip-chart-change',{bubbles:true}));
    }
    function stop() {playing=false;if(animation!==null)clearTimeout(animation);animation=null;}
    function navDraw() {
      nav.replaceChildren();tabs.replaceChildren();
      groups.forEach(([name,keys],i)=>{
        const b=button(name,'tac-group',()=>{group=i;const next=keys.find(k=>available.includes(k));if(next)choose(next);else navDraw();});
        b.disabled=!keys.some(k=>available.includes(k));
        b.setAttribute('aria-pressed',String(i===group));nav.append(b);
      });
      for(const k of groups[group][1]) {
        const b=button(k+' · '+names[k],'tac-tab',()=>choose(k));
        b.disabled=!available.includes(k);b.setAttribute('aria-pressed',String(k===key));
        if(b.disabled)b.title='Sin evidencia dibujable';tabs.append(b);
      }
    }
    function choose(k) {
      if(!available.includes(k))return;
      stop();key=k;group=rootGroup(k);selected='';page=0;categoryPage=0;filter.team='';filter.player='';navDraw();drawBody();
    }
    function recordKey(r) {return r.id+'@'+r.time+'@'+(r.snap?.id||'');}
    function isSample() {return ['V01','V05','V12','V13','V14','V15'].includes(key);}
    function canSeek(t) {return !!options.canSeek?.(t);}
    function seek(t) {if(canSeek(t))options.seek?.(t);}
    function drawBody() {
      body.replaceChildren();model.filter={...filter,playerTeams};
      currentList=filterRecords(model.data[key],model.filter,key);
      const matching=currentList.find(r=>recordKey(r)===selected);
      selectedRecord=matching||currentList[0]||null;selected=selectedRecord?recordKey(selectedRecord):'';
      save();
      const title=html('div','tac-chart-head'), text=html('div');
      text.append(html('div','tac-kicker',key),html('h3','',names[key]),html('p','tac-description',descriptions[key]));
      const expand=button(expanded?'Cerrar ampliación':'Ampliar','tac-quiet',()=>toggleExpand());
      title.append(text,expand);body.append(title);
      const filterPanel=html('details','tac-filter-panel');filterPanel.open=filtersOpen;
      filterPanel.append(html('summary','','Filtros'));
      filterPanel.addEventListener('toggle',()=>{if(filterPanel.isConnected)filtersOpen=filterPanel.open;});
      const controls=html('div','tac-filters');filterPanel.append(controls);body.append(filterPanel);
      const teamIds=new Set(), playerIds=new Set();
      for(const r of model.data[key]) {
        if(r.team)teamIds.add(r.team);
        for(const id of r.ids) {playerIds.add(id);if(playerTeams.get(id))teamIds.add(playerTeams.get(id));}
      }
      if(!teamIds.has(filter.team))filter.team='';
      if(!playerIds.has(filter.player))filter.player='';
      if(teamIds.size) selectField(controls,'Equipo',[['','Todos'],...[...teamIds].map(id=>[id,teamName(model,id)])],filter.team,
        v=>{filter.team=v;filter.player='';selected='';page=0;stop();drawBody();});
      if(playerIds.size) selectField(controls,'Jugador',[['','Todos'],...[...playerIds].map(id=>[id,playerName(model,id)])],filter.player,
        v=>{filter.player=v;selected='';page=0;stop();drawBody();});
      for(const [field,title] of [['from','Desde (s)'],['to','Hasta (s)']]) {
        const l=html('label','',title), input=html('input');input.type='number';input.min='0';input.max=String(model.limit);
        input.step='any';input.value=String(filter[field]);
        input.addEventListener('change',()=>{
          const n=Number(input.value);
          if(input.value===''||!Number.isFinite(n)) {input.value=String(filter[field]);return;}
          filter[field]=Math.max(0,Math.min(model.limit,n));
          if(filter.from>filter.to) filter[field==='from'?'to':'from']=filter[field];
          model=build(d,flags,options.duration,filter);
          selected='';page=0;stop();drawBody();
        });l.append(input);controls.append(l);
      }
      controls.append(button('Restablecer','tac-quiet',()=>{filter.team='';filter.player='';filter.from=0;filter.to=model.limit;
        model=build(d,flags,options.duration,filter);selected='';page=0;stop();drawBody();}));
      if(model.truncated.has(key)) body.append(html('p','tac-hint','Se muestran hasta 2000 coincidencias. Reduce el intervalo para consultar otras.'));
      if(!currentList.length && key!=='V18') {
        body.append(html('p','tac-empty','Ningún registro coincide con estos filtros.'));currentSVG=null;return;
      }
      if(!currentList.length) body.append(html('p','tac-empty','Ningún intervalo asignado coincide con estos filtros.'));
      const legend=html('div','tac-legend');
      for(const [id] of model.teams) if(teamIds.has(id) && ['V02','V03','V04','V05','V06','V07','V09','V10','V11','V12','V13','V18'].includes(key)) {
        const item=html('span','tac-legend-item'),sw=html('i','tac-swatch');sw.style.backgroundColor=color(model,id);
        item.append(sw,document.createTextNode(teamName(model,id)));
        if(key==='V09') item.append(document.createTextNode(model.teams.get(id)?.attack_direction==='increasing_x'?' →':' ←'));
        legend.append(item);
      }
      if(key==='V01') legend.append(html('span','tac-legend-item','● Balón · muestra registrada'));
      const bases=[...new Set(currentList.map(r=>r.basis))];
      for(const basis of bases) {
        const item=html('span','tac-legend-item'), sw=html('i','tac-basis '+basis);
        item.append(sw,document.createTextNode(basisNames[basis]||basis));legend.append(item);
      }
      if(key==='V02') legend.append(html('span','tac-legend-item','Línea continua · completado / discontinua · no completado'));
      if(key==='V06') legend.append(html('span','tac-legend-item','Línea discontinua · extremos declarados'));
      if(key==='V10') legend.append(html('span','tac-legend-item','● Origen · círculo abierto · destino conocido'));
      if(key==='V08') legend.append(html('span','tac-legend-item','Celdas vacías · sin eventos ubicados en la muestra'));
      if(key==='V11'||key==='V12') legend.append(html('span','tac-legend-item','Contorno discontinuo · región aproximada'));
      if(key==='V18') {const item=html('span','tac-legend-item');item.append(html('i','tac-basis unknown'),document.createTextNode('Sin asignar'));legend.append(item);}
      body.append(legend);
      const metrics=html('div','tac-metrics');body.append(metrics);
      const stage=html('div','tac-stage');body.append(stage);
      const chartPages=html('div','tac-pages');body.append(chartPages);
      const sampleBar=html('div','tac-sample-bar');
      if(isSample()) body.append(sampleBar);
      const progress=html('div','tac-progress');progress.setAttribute('aria-hidden','true');
      const progressFill=html('span');progress.append(progressFill);body.append(progress);
      const hint=html('p','tac-hint');hint.setAttribute('role','status');body.append(hint);
      const inspector=html('div','tac-inspector');body.append(inspector);
      const pageSize=key==='V04'||key==='V07'||key==='V16'?8:40;
      const sampleKey=isSample(), aggregate=key==='V08'||key==='V17'||key==='V18';
      const pageCount=Math.max(1,Math.ceil(currentList.length/pageSize));page=Math.min(page,pageCount-1);
      const categoryCount=key==='V17'?Math.ceil(new Set(currentList.map(r=>r.r.type_id)).size/12):1;
      categoryPage=Math.min(categoryPage,Math.max(0,categoryCount-1));
      const activate=r=>{
        const focused=stage.contains(document.activeElement)?document.activeElement.getAttribute('aria-label'):null;
        stop();selectedRecord=r;selected=recordKey(r);save();paint();
        if(focused) [...stage.querySelectorAll('[aria-label]')].find(n=>n.getAttribute('aria-label')===focused)?.focus();
      };
      function paint() {
        const open=!!inspector.querySelector('.tac-record-list')?.open;
        metrics.replaceChildren();metrics.hidden=!['V12','V17'].includes(key);
        if(key==='V12' && selectedRecord) {
          metrics.append(html('span','tac-metric-label','Visibles en la región · '+time(selectedRecord.time)+' · '+basisNames[selectedRecord.snap.basis]));
          for(const [id,n] of selectedRecord.counts) {
            const item=html('span','tac-metric'), value=html('b','',n);
            value.style.color=color(model,id);item.append(value,document.createTextNode(teamName(model,id)));metrics.append(item);
          }
        }
        if(key==='V17') metrics.append(html('span','tac-metric-label','Cobertura comunicada'),
          html('span','',d.metadata?.coverage||'Sin información de cobertura.'));
        if(key==='V13') {
          legend.querySelectorAll('.tac-group-legend').forEach(n=>n.remove());
          selectedRecord?.r.groups.forEach((g,i)=>{
            const item=html('span','tac-legend-item tac-group-legend'),sw=html('i','tac-swatch');
            sw.style.borderColor=palette[(i+2)%palette.length];item.append(sw,document.createTextNode(g.label));legend.append(item);
          });
        }
        const visible=sampleKey||aggregate?currentList:currentList.slice(page*pageSize,(page+1)*pageSize);
        currentSVG=draw(model,key,visible,selectedRecord,activate,categoryPage);stage.replaceChildren(currentSVG);
        chartPages.replaceChildren();
        if(categoryCount>1) {
          const prev=button('Tipos anteriores','tac-quiet',()=>{categoryPage--;paint();});
          const next=button('Tipos siguientes','tac-quiet',()=>{categoryPage++;paint();});
          prev.disabled=categoryPage===0;next.disabled=categoryPage===categoryCount-1;
          chartPages.append(prev,html('span','',categoryPage+1+' / '+categoryCount),next);
        }
        stage.onpointerover=e=>{const t=e.target.closest?.('[aria-label]');if(t&&t!==currentSVG)hint.textContent=t.getAttribute('aria-label');};
        stage.onfocusin=e=>{const t=e.target.closest?.('[aria-label]');if(t&&t!==currentSVG)hint.textContent=t.getAttribute('aria-label');};
        hint.textContent=selectedRecord?describe(model,key,selectedRecord):'';
        renderSample();renderInspector();
        if(open) inspector.querySelector('.tac-record-list').open=true;
      }
      function renderSample() {
        if(!sampleKey)return;
        sampleBar.replaceChildren();
        const l=html('label','','Registro mostrado'), s=html('select');
        currentList.forEach((r,i)=>s.append(new Option(time(r.time)+' · '+r.id,String(i))));
        s.value=String(Math.max(0,currentList.indexOf(selectedRecord)));
        s.addEventListener('change',()=>{stop();selectedRecord=currentList[Number(s.value)];selected=recordKey(selectedRecord);
          save();paint();sampleBar.querySelector('select')?.focus({preventScroll:true});});
        l.append(s);sampleBar.append(l);
        if(['V01','V05','V12','V13'].includes(key)) {
          const anim=button(playing?'Pausar muestras':'Animar muestras','tac-quiet',()=>{
            if(playing){stop();renderSample();return;}
            if(new Set(currentList.map(r=>r.time)).size<2)return;
            playing=true;started=performance.now();offset=selectedRecord?.time||currentList[0].time;
            const step=()=>{
              if(!playing)return;
              const t=offset+(performance.now()-started)/1000;
              const r=[...currentList].reverse().find(x=>x.time<=t)||currentList[0];
              if(r!==selectedRecord){selectedRecord=r;selected=recordKey(r);save();paint();}
              const next=currentList.find(x=>x.time>t);
              if(!next){stop();renderSample();return;}
              animation=setTimeout(step,Math.max(10,(next.time-t)*1000));
            };animation=setTimeout(step,10);renderSample();
          });
          anim.disabled=new Set(currentList.map(r=>r.time)).size<2;sampleBar.append(anim);
          const l2=html('label','tac-check'), check=html('input');check.type='checkbox';check.checked=follow;
          check.disabled=!options.verified?.();check.addEventListener('change',()=>{follow=check.checked;});
          l2.append(check,document.createTextNode('Seguir vídeo'));sampleBar.append(l2);
        }
      }
      function renderInspector() {
        inspector.replaceChildren();
        if(selectedRecord) {
          const info=html('div','tac-selection');
          info.append(html('strong','','Registro seleccionado'),html('p','',describe(model,key,selectedRecord)));
          const actions=html('div','tac-actions');
          const jump=button('Ir a '+time(selectedRecord.time),'tac-quiet',()=>seek(selectedRecord.time));
          jump.disabled=!canSeek(selectedRecord.time);actions.append(jump);
          if(key==='V14') info.append(html('p','tac-hypothesis','La alternativa es hipotética.'));
          if(key==='V15') {
            info.append(html('p','tac-hypothesis','La relación requiere interpretación.'));
            for(const e of [selectedRecord.a,selectedRecord.b])
              info.append(html('p','tac-hint',time(e.time_s)+' · '+eventName(model,e)+' · '+e.description));
          }
          if(key==='V14') {
            const e=model.events.get(selectedRecord.r.event_id);
            if(e) info.append(html('p','tac-hint',eventName(model,e)+' · '+e.description));
          }
          if(key==='V04') info.append(html('p','tac-hint',model.d.coordinate_system?.scale==='assumed'?'Dimensiones supuestas.':'Dimensiones declaradas.'));
          if(key==='V17') info.append(html('p','tac-hint','Cobertura · '+(d.metadata?.coverage||'No comunicada.')));
          if(key==='V13') info.append(html('p','tac-hint',selectedRecord.r.groups.map(g=>g.label+' · '+g.player_ids.map(id=>playerName(model,id)).join(', ')).join(' / ')));
          if(key==='V12') info.append(html('p','tac-hint','Recuentos limitados a jugadores identificados en la región y la instantánea.'));
          info.append(actions);inspector.append(info);
        }
        const list=html('div','tac-records');
        const n=Math.ceil(currentList.length/pageSize);
        const slice=currentList.slice(page*pageSize,(page+1)*pageSize);
        const details=html('details','tac-record-list');details.append(html('summary','','Registros de la muestra ('+currentList.length+')'));
        const grid=html('div','tac-record-grid');
        for(const r of slice) {
          const b=button(time(r.time)+' · '+describe(model,key,r).split(' · ').slice(-1)[0].slice(0,70),'tac-record',()=>{
            stop();selectedRecord=r;selected=recordKey(r);save();paint();
            inspector.querySelector('.tac-record[aria-pressed=true]')?.focus({preventScroll:true});
          });b.setAttribute('aria-pressed',String(r===selectedRecord));grid.append(b);
        }
        details.append(grid);list.append(details);
        if(n>1) {
          const movePage=delta=>{stop();page+=delta;selected=recordKey(currentList[page*pageSize]);drawBody();};
          const pages=html('div','tac-pages'),prev=button('Anterior','tac-quiet',()=>movePage(-1)),
            next=button('Siguiente','tac-quiet',()=>movePage(1));
          prev.disabled=page===0;next.disabled=page===n-1;
          pages.append(prev,html('span','',String(page+1)+' / '+n),next);list.append(pages);
        }
        inspector.append(list);
      }
      function sync(t) {
        if(!Number.isFinite(t))return;
        progressFill.style.width=(model.limit?Math.max(0,Math.min(100,t/model.limit*100)):0)+'%';
      }
      sync(lastTime);paint();
      shell._tacSync=t=>{
        sync(t);
        if(!isSample()||!follow||!options.verified?.()||playing||!['V01','V05','V12','V13'].includes(key))return;
        const r=[...currentList].reverse().find(x=>x.time<=t);
        if(r && r!==selectedRecord) {selectedRecord=r;selected=recordKey(r);save();paint();}
      };
      shell._tacSync(lastTime);
    }
    function toggleExpand() {
      expanded=!expanded;
      if(expanded && typeof HTMLDialogElement!=='undefined' && HTMLDialogElement.prototype.showModal) {
        dialog=html('dialog','tac-dialog');dialog.setAttribute('aria-label','Visualización ampliada');
        document.body.append(dialog);dialog.append(shell);
        dialog.addEventListener('cancel',e=>{e.preventDefault();toggleExpand();});
        dialog.showModal();
      } else if(!expanded && dialog) {
        dialog.close();host.append(shell);dialog.remove();dialog=null;
      } else shell.classList.toggle('tac-expanded',expanded);
      stop();drawBody();
      shell.querySelector('.tac-chart-head button')?.focus();
    }
    shell.addEventListener('keydown',e=>{if(e.key==='Escape'&&expanded){e.preventDefault();toggleExpand();}});
    shell.clipChartExport=()=>serializeSVG(currentSVG);
    navDraw();drawBody();
    host.dispatchEvent(new CustomEvent('clip-chart-ready',{bubbles:true,detail:{getId:()=>key,getSVG:()=>shell.clipChartExport()}}));
    return {available:available.map(id=>({id,name:names[id]})), snapshot(){
      const svg=shell.clipChartExport();
      if(!svg) return null;
      const note=['Vista '+key,filter.team&&'Equipo '+filter.team,filter.player&&'Jugador '+filter.player,
        'Intervalo '+filter.from+'–'+filter.to+' s',selected&&'Registro '+selected,
        'Página '+(page+1),'Tipos '+(categoryPage+1)].filter(Boolean).join(' · ');
      return {id:key,svg,note:note.slice(0,500)};
    },sync(t){lastTime=t;if(shell.isConnected)shell._tacSync?.(t);},dispose(){
      stop();narrowQuery.removeEventListener('change',resizeFilters);
      if(dialog){dialog.close();dialog.remove();dialog=null;}shell.remove();
    }};
  }
  return {...api,render,serializeSVG};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = ClipVisuals;
