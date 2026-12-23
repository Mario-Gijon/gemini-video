/* Clips visualizations. All source labels enter the DOM as text nodes. */
const ClipVisuals = (() => {
  const NS = 'http://www.w3.org/2000/svg';
  const physical = r => r && (r.basis === 'observed' || r.basis === 'estimated');
  const present = (...xs) => xs.every(x => x !== null && x !== undefined);
  const rows = (d, key) => Array.isArray(d[key]) ? d[key] : [];
  const movementPoints = m => [m.start,...(m.waypoints||[]).map(p=>p.point),m.end].filter(Boolean);
  const index = list => new Map(list.map(r => [r.id, r]));
  const names = {
    V01:'Balón en el tiempo', V02:'Mapa de pases', V03:'Red de pases', V04:'Distancia de pase',
    V05:'Posición táctica', V06:'Movimientos sin balón', V07:'Línea de tiempo', V08:'Secuencia de pases',
    V09:'Progresión territorial', V10:'Remates', V11:'Espacios libres', V12:'Superioridad visible',
    V13:'Estructuras tácticas', V14:'Decisiones tácticas', V15:'Causas y consecuencias', V16:'Evidencias del vídeo',
    V17:'Eventos y cobertura', V18:'Posesión', V19:'Reconstrucción de la jugada'
  };
  const groups = [
    ['Juego y balón',['V01','V02','V03','V04','V09','V10','V19']],
    ['Posición y espacio',['V05','V06','V08','V11','V12','V13']],
    ['Lectura y evidencia',['V07','V14','V15','V16','V17','V18']]
  ];
  const descriptions = {
    V01:'Explora las detecciones del balón en el tiempo. Puedes interpolar visualmente tramos compatibles; no es seguimiento real.',
    V02:'Extremos de pases con equipo y resultado conocidos. Las líneas indican desplazamiento entre extremos.',
    V03:'Conexiones entre IDs de jugadores. La disposición es una red abstracta, sin posiciones de campo.',
    V04:'Distancia recta entre extremos según las dimensiones declaradas. No mide la trayectoria recorrida.',
    V05:'Consulta las instantáneas de jugadores disponibles, sin completar las posiciones ausentes.',
    V06:'Movimiento sin balón declarado. Los puntos internos muestran cambios de trayectoria cuando constan.',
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
    V18:'Intervalos de posesión declarados. Los huecos y equipos desconocidos permanecen sin asignar.',
    V19:'Campo 2D con cobertura parcial. El borde discontinuo indica una estimación visual y la referencia atenuada carece de evidencia actual. El aro amarillo indica posesión explícita.'
  };
  const basisNames = {observed:'Observado', estimated:'Estimado', interpreted:'Interpretativo', hypothetical:'Hipotético'};
  const outcomeNames = {successful:'Completado', unsuccessful:'No completado', unknown:'Resultado desconocido'};
  const palette = ['#b99aff','#55d9c0','#ffbe72','#82baff','#f39acb','#d3d982'];
  const inRegion = (p, r) => p.x >= r.start.x && p.x <= r.end.x && p.y >= r.start.y && p.y <= r.end.y;
  // Piecewise presentation paths. All times and identities come from the report.
  function reconstruction(d) {
    const coord=d.coordinate_system, events=index(rows(d,'events')), evidence=index(rows(d,'evidence'));
    const players=index(rows(d,'players')), movements=index(rows(d,'movements'));
    const raw=new Map(), result=new Map(), ball='';
    if(!coord)return result;
    const valid=p=>p && Number.isFinite(p.x) && Number.isFinite(p.y) &&
      p.x>=0 && p.y>=0 && p.x<=(coord.system==='metres'?coord.length_m:100) &&
      p.y<=(coord.system==='metres'?coord.width_m:100);
    const add=(id,t,p,source,basis,team,series,links=[])=>{
      if(!Number.isFinite(t)||t<0||!valid(p))return;
      if(!raw.has(id))raw.set(id,[]);
      raw.get(id).push({time:t,point:p,source,basis,team,series,links:[...links]});
    };
    const gaps=rows(d,'visibility_gaps').filter(physical);
    const blocked=(id,a,b)=>gaps.some(g=>(g.subject==='scene'||
      (id===ball?g.subject==='ball':g.subject==='player'&&g.player_id===id)) &&
      g.start_s<b && g.end_s>a);
    const covered=(r,e,start,end)=>{
      const ids=[...(r.evidence_ids||[]),...(e.evidence_ids||[])];
      return [...evidence.values()].some(x=>(ids.includes(x.id)||(x.event_ids||[]).includes(e.id)) &&
        physical(x)&&x.start_s<=start&&x.end_s>=end);
    };
    for(const b of rows(d,'ball_positions').filter(physical))
      add(ball,b.time_s,b.point,b.id,b.basis,b.team_id,null,b.evidence_ids||[]);
    for(const s of rows(d,'player_snapshots').filter(physical))
      for(const p of s.players||[])add(p.player_id,s.time_s,p.point,s.id,s.basis,null,null,s.evidence_ids||[]);
    const paths=new Map();
    for(const m of rows(d,'movements').filter(physical)) {
      if(!players.has(m.player_id)||!(m.end_s>m.start_s))continue;
      const pts=[{time_s:m.start_s,point:m.start},...(m.waypoints||[]),{time_s:m.end_s,point:m.end}];
      if(pts.some((p,i)=>!Number.isFinite(p.time_s)||(i&&p.time_s<=pts[i-1].time_s)))continue;
      for(const p of pts)add(m.player_id,p.time_s,p.point,m.id,m.basis,null,m.id);
      if(!paths.has(m.player_id))paths.set(m.player_id,[]);
      paths.get(m.player_id).push({id:m.id,pts:pts.filter(p=>valid(p.point))});
    }
    const flights=[];
    for(const p of rows(d,'passes').filter(physical)) {
      const e=events.get(p.event_id);
      if(!e||!physical(e)||!['successful','unsuccessful'].includes(p.outcome)||
         !Number.isFinite(e.time_s)||!(e.end_s>e.time_s)||!valid(p.start)||!valid(p.end)||
         !covered(p,e,e.time_s,e.end_s))continue;
      flights.push({id:p.id,start:e.time_s,end:e.end_s,a:p.start,b:p.end,basis:p.basis,team:p.team_id});
    }
    for(const s of rows(d,'shots').filter(physical)) {
      const e=events.get(s.event_id);
      if(!e||!physical(e)||!Number.isFinite(e.time_s)||!(s.flight_end_s>e.time_s)||
        !valid(s.origin)||!valid(s.destination)||!covered(s,e,e.time_s,s.flight_end_s))continue;
      flights.push({id:s.id,start:e.time_s,end:s.flight_end_s,a:s.origin,b:s.destination,basis:s.basis,team:s.team_id});
    }
    for(const f of flights) {
      add(ball,f.start,f.a,f.id,f.basis,f.team,f.id);
      add(ball,f.end,f.b,f.id,f.basis,f.team,f.id);
    }
    const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
    const conflicts=new Map();
    for(const [id,list] of paths){
      const bad=[];
      let until=-1;
      const spans=list.filter(p=>p.pts.length>1).map(p=>[p.pts[0].time_s,p.pts.at(-1).time_s])
        .sort((a,b)=>a[0]-b[0]);
      // Overlapping movement declarations cannot establish a unique path.
      for(const [start,end] of spans){
        if(start<until)bad.push([start,Math.min(end,until)]);
        until=Math.max(until,end);
      }
      conflicts.set(id,bad);
      // A snapshot inside a movement is another anchor for that path.
      // Its position can differ from a straight estimate between endpoints.
      for(const n of raw.get(id)||[])if(!n.series){
        const supporting=list.filter(p=>p.pts.length>1&&p.pts[0].time_s<=n.time&&n.time<=p.pts.at(-1).time_s);
        if(supporting.length)n.seriesSet=new Set(supporting.map(p=>p.id));
      }
    }
    const ballBad=[];
    const flightAt=(f,t)=>({x:f.a.x+(f.b.x-f.a.x)*(t-f.start)/(f.end-f.start),
      y:f.a.y+(f.b.y-f.a.y)*(t-f.start)/(f.end-f.start)});
    for(let i=0;i<flights.length;i++){
      const f=flights[i];
      if(blocked(ball,f.start,f.end))ballBad.push([f.start,f.end]);
      for(let j=i+1;j<flights.length;j++){
        const h=flights[j],a=Math.max(f.start,h.start),b=Math.min(f.end,h.end);
        if(b>a)ballBad.push([a,b]);
      }
      for(const n of raw.get(ball)||[])if(n.time>f.start&&n.time<f.end &&
        distance(n.point,flightAt(f,n.time))>2)ballBad.push([f.start,f.end]);
    }
    // Unknown flight bounds are barriers. An event time alone cannot establish flight.
    const barriers=[];
    for(const group of ['passes','shots'])for(const r of rows(d,group).filter(physical)){
      const e=events.get(r.event_id);
      if(e&&!flights.some(f=>f.id===r.id))barriers.push([e.time_s,e.end_s>e.time_s?e.end_s:e.time_s]);
    }
    for(const s of rows(d,'shots').filter(physical)){
      const e=events.get(s.event_id);
      if(e&&physical(e)&&!flights.some(f=>f.id===s.id))
        add(ball,e.time_s,s.origin,s.id,s.basis,s.team_id);
    }
    const tooFast=(id,a,b)=>{
      const metric=['known','assumed'].includes(coord.scale);
      const sx=metric&&coord.system==='pitch_percent'?coord.length_m/100:1;
      const sy=metric&&coord.system==='pitch_percent'?coord.width_m/100:1;
      return Math.hypot((b.point.x-a.point.x)*sx,(b.point.y-a.point.y)*sy)/(b.time-a.time)>(id===ball?35:12);
    };
    for(const [id,items] of raw) {
      items.sort((a,b)=>a.time-b.time);
      const nodes=[];
      for(const n of items) {
        const last=nodes[nodes.length-1];
        if(last&&last.time===n.time){
          if(distance(last.point,n.point)>1e-6)last.conflict=true;
          (last.seriesSet||=new Set([last.series])).add(n.series);
          last.links.push(...n.links);
          if(n.basis==='observed')last.basis='observed';
        }else nodes.push({...n});
      }
      const bad=id===ball?ballBad:(conflicts.get(id)||[]), segments=[];
      for(let i=1;i<nodes.length;i++){
        const a=nodes[i-1],b=nodes[i],dt=b.time-a.time;
        const shared=(a.seriesSet||new Set([a.series]));
        const common=[...(b.seriesSet||new Set([b.series]))].filter(x=>x&&shared.has(x));
        const series=common.length>0;
        const links=[...a.links.filter(x=>b.links.includes(x)),
          ...common.flatMap(x=>movements.get(x)?.evidence_ids||[])];
        const supported=links.some(id=>{const e=evidence.get(id);
          return physical(e)&&e.start_s<=a.time&&e.end_s>=b.time;});
        const flight=id===ball&&flights.find(f=>f.start<=a.time&&b.time<=f.end);
        // A schematic bridge between compatible anchors is not evidence of flight.
        // Explicit gaps, conflicts and incompatible displacement block interpolation.
        if(!a.conflict&&!b.conflict&&dt>0&&!blocked(id,a.time,b.time)&&
          !bad.some(([x,y])=>a.time<y&&b.time>x)&&!tooFast(id,a,b))
          segments.push({a,b,flight:!!flight,supported});
      }
      result.set(id,{nodes,segments,bad,blocked,id});
    }
    const holders=[];
    for(const p of rows(d,'possession_intervals')){
      const player=players.get(p.player_id);
      if(p.basis!=='observed'||!player||!p.team_id||player.team_id!==p.team_id||
        !result.has(p.player_id))continue;
      const linked=(p.evidence_ids||[]).some(id=>{const e=evidence.get(id);
        return e?.basis==='observed'&&e.start_s<=p.start_s&&e.end_s>=p.end_s;});
      if(!linked)continue;
      holders.push(p);
    }
    // Conflicting possession intervals never establish a holder.
    const safe=holders.filter(p=>!rows(d,'possession_intervals').some(q=>q!==p&&
      q.start_s<p.end_s&&p.start_s<q.end_s)&&
      ![...flights.map(f=>[f.start,f.end]),...barriers].some(([a,b])=>
        a<p.end_s&&(b>a?b>p.start_s:a>=p.start_s)));
    if(safe.length&&!result.has(ball))result.set(ball,{nodes:[],segments:[],bad:ballBad,blocked,id:ball});
    if(result.has(ball)){
      const track=result.get(ball);
      track.holders=safe;track.tracks=result;
      // Do not follow a holder when an observed ball sample contradicts that path.
      track.holders=safe.filter(p=>!(track.nodes||[]).some(n=>{
        if(n.time<p.start_s||n.time>=p.end_s||n.basis!=='observed')return false;
        const q=trackAt(result.get(p.player_id),n.time);
        return q&&q.kind!=='reference'&&q.point&&distance(n.point,q.point)>2;
      }));
    }
    return result;
  }
  function trackAt(track,t) {
    if(!track||!Number.isFinite(t))return null;
    const ambiguous=track.bad?.some(([a,b])=>a<=t&&t<b);
    if(track.blocked?.(track.id,t,t+1e-9)||track.id===''&&ambiguous)
      return {point:null,time:t,kind:'gap'};
    const flight=track.segments.find(s=>s.flight&&s.a.time<=t&&t<=s.b.time);
    const holder=!flight&&track.holders?.find(p=>p.start_s<=t&&t<p.end_s);
    if(holder){
      const p=trackAt(track.tracks.get(holder.player_id),t);
      if(p&&(p.kind==='sample'||p.kind==='interpolated'&&p.supported))
        return {...p,kind:'possession',team:holder.team_id,player:holder.player_id};
    }
    if(!track.nodes.length)return null;
    const exact=track.nodes.find(n=>n.time===t);
    if(exact)return {point:exact.conflict?null:exact.point,time:exact.time,
      basis:exact.basis,team:exact.team,player:exact.player,kind:exact.conflict?'gap':'sample'};
    if(ambiguous)return {point:null,time:t,kind:'gap'};
    const segment=track.segments.find(({a,b})=>a.time<t&&t<b.time);
    if(segment) {
      const {a,b}=segment,f=(t-a.time)/(b.time-a.time);
      return {point:{x:a.point.x+(b.point.x-a.point.x)*f,y:a.point.y+(b.point.y-a.point.y)*f},time:t,
        team:a.team===b.team?a.team:null,player:a.player===b.player?a.player:null,supported:segment.supported,kind:'interpolated'};
    }
    if(track.strict)return null;
    const previous=[...track.nodes].reverse().find(n=>n.time<=t);
    if(!previous)return null;
    return {point:previous.conflict?null:previous.point,time:previous.time,kind:previous.conflict?'gap':'reference'};
  }
  function trackingTracks(d) {
    const samples=[...rows(d,'tracking_samples')].sort((a,b)=>a.time_s-b.time_s);
    const players=index(rows(d,'players')), tracks=new Map(), gaps=rows(d,'visibility_gaps').filter(physical);
    function add(id,s,p,i,player=null) {
      if(!p)return;
      if(gaps.some(g=>(g.subject==='scene'||(id===''?g.subject==='ball':g.subject==='player'&&g.player_id===id))&&
        g.start_s<=s.time_s&&s.time_s<g.end_s))return;
      if(!tracks.has(id))tracks.set(id,{nodes:[],segments:[],strict:true,id});
      tracks.get(id).nodes.push({time:s.time_s,point:p,basis:'estimated',index:i,
        team:players.get(id)?.team_id||players.get(player)?.team_id,player});
    }
    samples.forEach((s,i)=>{
      for(const p of s.players||[])add(p.player_id,s,p.point,i);
      add('',s,s.ball,i,s.carrier_id||null);
    });
    for(const [id,tr] of tracks)for(let i=1;i<tr.nodes.length;i++){
      const a=tr.nodes[i-1],b=tr.nodes[i],dt=b.time-a.time;
      const blocked=gaps.some(g=>(g.subject==='scene'||(id===''?g.subject==='ball':
        g.subject==='player'&&g.player_id===id))&&g.start_s<b.time&&g.end_s>a.time);
      const c=d.coordinate_system, sx=c?.system==='pitch_percent'&&c.length_m?c.length_m/100:1,
        sy=c?.system==='pitch_percent'&&c.width_m?c.width_m/100:1;
      const speed=Math.hypot((b.point.x-a.point.x)*sx,(b.point.y-a.point.y)*sy)/dt;
      if(b.index===a.index+1&&dt>0&&dt<=1.6&&!blocked&&speed<=(id===''?35:12))
        tr.segments.push({a,b});
    }
    tracks.carrierAt=t=>{
      const i=samples.findIndex(s=>s.time_s>=t);
      if(i<0)return null;
      const b=samples[i],a=samples[i-1];
      if(b.time_s===t)return b.carrier_id||null;
      return a&&b.time_s-a.time_s<=1.6&&a.carrier_id&&a.carrier_id===b.carrier_id?a.carrier_id:null;
    };
    return tracks;
  }
  const viewModes={V01:'approximate',V02:'static',V19:'approximate'};
  const defaultMode=key=>viewModes[key]||'discrete';
  const aggregate=(key,sequence,density)=>key==='V17'||key==='V18'||key==='V03'&&!sequence||key==='V08'&&!sequence||
    key==='V02'&&density==='static';
  // Visual interpolation, not a new observation or measured tracking. Only
  // bounded adjacent samples sharing evidence, possession and confirmed camera
  // continuity qualify. Original estimated points remain estimates; unknown
  // pitch scale uses relative-coordinate plausibility, never metres/second.
  function interpolate(a,b,t,context) {
    if(!context.cameraConfirmed || !physical(a) || !physical(b) ||
       !Number.isFinite(t) || !(a.time_s<t && t<b.time_s)) return null;
    const dt=b.time_s-a.time_s, coord=context.coord;
    if(!coord || !['pitch_percent','metres'].includes(coord.system) || dt>(context.player ? 2.5 : 3)) return null;
    const metric=['known','assumed'].includes(coord.scale);
    if(!metric && !(coord.scale==='unknown' && coord.system==='pitch_percent')) return null;
    if(context.player ? (!context.playerId || !a.playerIds?.includes(context.playerId) || !b.playerIds?.includes(context.playerId))
                      : (!a.team_id || a.team_id!==b.team_id)) return null;
    const shared=(a.evidence_ids||[]).some(id=>(b.evidence_ids||[]).includes(id) &&
      context.evidence.some(e=>e.id===id && e.start_s<=a.time_s && e.end_s>=b.time_s));
    if(!shared) return null;
    const possession=context.possessions.find(p=>p.basis==='observed' && p.team_id &&
      p.start_s<=a.time_s && p.end_s>=b.time_s && (context.player || p.team_id===a.team_id));
    if(!possession) return null;
    const p=context.aPoint,q=context.bPoint;
    if(!p||!q) return null;
    // Guard relative displacement in percentage-coordinate units/s if scale
    // is absent (not a physical velocity). Known scale preserves metric guard.
    const sx=metric && coord.system==='pitch_percent'?coord.length_m/100:1;
    const sy=metric && coord.system==='pitch_percent'?coord.width_m/100:1;
    const speed=Math.hypot((q.x-p.x)*sx,(q.y-p.y)*sy)/dt;
    if(!Number.isFinite(speed)||speed>(context.player?12:35)) return null;
    const f=(t-a.time_s)/dt;
    return {x:p.x+(q.x-p.x)*f,y:p.y+(q.y-p.y)*f};
  }
  function passNetwork(list,d,scope={}) {
    const observed=list.filter(r=>r.basis==='observed' && r.ids.length===2 && r.team);
    const links=new Set(observed.map(r=>r.ids.join('|')));
    const positions=new Map();
    for(const s of rows(d,'player_snapshots').filter(s=>s.basis==='observed' &&
        s.time_s >= (scope.from??0) && s.time_s <= (scope.to??Infinity)))
      for(const p of s.players) {
        if(!positions.has(p.player_id)) positions.set(p.player_id,new Map());
        positions.get(p.player_id).set(s.time_s,p.point);
      }
    const ids=[...new Set(observed.flatMap(r=>r.ids))];
    if(observed.length<3 || links.size<2 || ids.length<3 || ids.some(id=>(positions.get(id)?.size||0)<2)) return null;
    return new Map(ids.map(id=>{const ps=[...positions.get(id).values()];return [id,{x:ps.reduce((s,p)=>s+p.x,0)/ps.length,y:ps.reduce((s,p)=>s+p.y,0)/ps.length}];}));
  }
  // Hold the last recorded sample only between the first and last timestamps.
  // Outside that closed interval there is no sample. No interpolation is performed.
  function sampleAt(list, t, from, to) {
    if (!Number.isFinite(t) || t < from || t > to || !list.length) return null;
    const upper=n=>{let lo=0,hi=list.length;
      while(lo<hi){const mid=(lo+hi)>>>1;if(list[mid].time<=n)lo=mid+1;else hi=mid;}return lo;};
    const i=upper(t)-1, last=upper(to)-1, r=list[i];
    return r && r.time>=from && i<=last && t<=list[last].time ? r : null;
  }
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
    const passSequence=[];
    for(const p of rows(d,'passes').filter(physical)) {
      const t=eventTime(p);
      passSequence.push({id:p.id,time:t,order:passSequence.length,end:null,team:p.team_id,
        ids:[p.from_player_id,p.to_player_id].filter(Boolean),basis:p.basis,r:p});
    }
    if(passSequence.every(r=>Number.isFinite(r.time)))passSequence.sort((a,b)=>a.time-b.time||a.order-b.order);
    if (new Set(ball.map(b=>b.time_s)).size >= 2)
      for (const b of ball) add('V01',b,b.time_s,null,b.team_id);
    for (const p of rows(d,'passes').filter(physical)) {
      const ids = [p.from_player_id,p.to_player_id];
      if (present(p.start,p.end,p.team_id,p.outcome) && p.outcome !== 'unknown')
        add('V02',p,eventTime(p),null,p.team_id,ids);
      if (present(p.from_player_id,p.to_player_id,p.team_id)) {
        const t=eventTime(p);
        if(Number.isFinite(t))add('V03',p,t,null,p.team_id,ids);
        else data.V03.push({id:p.id,time:null,end:null,team:p.team_id,ids:ids.filter(Boolean),basis:p.basis,r:p});
      }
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
      if (m.kind === 'off_ball' && movementPoints(m).length>=2) add('V06',m,m.start_s,m.end_s,playerTeam(m.player_id),[m.player_id]);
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
    for (const r of rows(d,'decisions')) add('V14',r,eventTime(r),events.get(r.event_id)?.end_s,
      playerTeam(r.player_id)||events.get(r.event_id)?.team_id,[r.player_id]);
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
    for(const b of ball)add('V19',b,b.time_s,null,b.team_id,[],{kind:'ball'});
    for(const s of snaps)if(s.players.length)add('V19',s,s.time_s,null,null,s.players.map(p=>p.player_id),{kind:'snapshot'});
    for(const m of rows(d,'movements').filter(physical))if(movementPoints(m).length)
      add('V19',m,m.start_s,m.end_s,playerTeam(m.player_id),[m.player_id],{kind:'movement'});
    for(const p of rows(d,'passes').filter(physical))if(present(p.start,p.end))
      add('V19',p,eventTime(p),null,p.team_id,[p.from_player_id,p.to_player_id],{kind:'pass'});
    for(const s of rows(d,'shots').filter(physical))if(s.origin)
      add('V19',s,eventTime(s),null,s.team_id,[s.player_id],{kind:'shot'});
    for(const s of rows(d,'tracking_samples'))add('V19',s,s.time_s,null,null,s.players.map(p=>p.player_id),{kind:'tracking'});
    let extent = 0;
    for (const key of ['events','possession_intervals','ball_positions','player_snapshots','movements',
      'spaces','tactical_structures','evidence','tracking_samples']) for(const r of rows(d,key))
      extent=Math.max(extent,r.time_s||0,r.start_s||0,r.end_s||0);
    const limits = [duration,d.metadata?.duration_s].filter(Number.isFinite);
    const declared = limits.length ? Math.min(...limits) : null;
    const limit=Number.isFinite(declared) ? declared : extent;
    for (const key of Object.keys(data)) {
      data[key].sort((a,b)=>a.time-b.time || a.id.localeCompare(b.id));
      if (!flags?.[key]) data[key]=[];
    }
    const neighbors=new Map();
    for(const group of ['ball_positions','player_snapshots']) {
      const all=[...rows(d,group)].sort((a,b)=>a.time_s-b.time_s);
      for(let i=0;i<all.length-1;i++)neighbors.set(all[i].id,all[i+1]);
    }
    return {d, flags, data, teams, players, events, types, limit, truncated, passSequence, neighbors,
      tracks:reconstruction(d), trackingTracks:trackingTracks(d), declared:Number.isFinite(declared)};
  }
  function filterRecords(list, f, key) {
    if(f.team && f.player && f.playerTeams.get(f.player) && f.playerTeams.get(f.player)!==f.team) return [];
    return list.filter(r=>{
      const end=Number.isFinite(r.end)?r.end:r.time;
      const lo=Math.min(r.time,end), hi=Math.max(r.time,end);
      if (hi < f.from || lo > f.to) return false;
      if (f.team && r.team!==f.team) {
        if (!(['V05','V19'].includes(key) && r.ids.some(id=>f.playerTeams.get(id)===f.team)) &&
          !(key==='V12' && r.snap?.players.some(p=>r.ids.includes(p.player_id)))) return false;
      }
      if (f.team && (key==='V05' || key==='V12' || key==='V19'&&!r.team) && !r.ids.some(id=>f.playerTeams.get(id)===f.team)) return false;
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
  const api = {names,groups,descriptions,basisNames,build,filterRecords,pitchGeometry,sampleAt,interpolate,passNetwork,
    reconstruction,trackingTracks,trackAt,defaultMode,aggregate};
  if (typeof document === 'undefined') return api;
  function html(tag, cls, value) {
    const n=document.createElement(tag); if (cls) n.className=cls;
    if (value !== undefined) n.textContent=String(value); return n;
  }
  function svg(tag, attrs={}, value) {
    const n=document.createElementNS(NS,tag);
    for (const [k,v] of Object.entries(attrs)) if (v !== undefined && v !== null)
      n.setAttribute(k,typeof v==='number' && /e/i.test(String(v)) ? String(Number(v.toFixed(8))) : String(v));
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
    const p=m.players.get(id);
    if(!p)return 'Jugador desconocido';
    const jersey=present(p.jersey)?'#'+p.jersey:'';
    return [p.name || p.role || 'Jugador sin nombre',jersey].filter(Boolean).join(' · ');
  }
  function playerLabel(m,id) {return playerName(m,id);}
  function playerMarker(m,id) {const jersey=m.players.get(id)?.jersey;return present(jersey)?'#'+jersey:'';}
  function rosterLabel(m,id) {return playerName(m,id)+' · '+teamName(m,m.players.get(id)?.team_id);}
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
  function playerGlyph(root,xy,m,id,action=null,reference=false,team=null,status='') {
    const c=color(m,m.players.get(id)?.team_id||team), title=(id?rosterLabel(m,id):'Jugador desconocido')+(status?' · '+status:'');
    const estimated=status && !status.startsWith('Muestra observada') && !reference;
    const n=mark(root,'circle',{cx:xy[0],cy:xy[1],r:10,fill:c,'fill-opacity':reference?.35:1,
      stroke:estimated?'#f0e2ff':'#181622','stroke-width':1.7,'stroke-dasharray':estimated?'3 2':null},title,action);
    const jersey=playerMarker(m,id);
    if(jersey)label(root,xy[0],xy[1]+3.5,jersey,{'text-anchor':'middle','font-size':9,
      fill:reference?'#d8cce8':'#181622','font-weight':700});
    return n;
  }
  function passInterval(m,r) {
    const e=m.events.get(r.r.event_id);
    if(!e||!Number.isFinite(e.time_s)||!(e.end_s>e.time_s))return null;
    const ids=[...(r.r.evidence_ids||[]),...(e.evidence_ids||[])];
    const linked=rows(m.d,'evidence').some(x=>(ids.includes(x.id)||(x.event_ids||[]).includes(e.id)) &&
      physical(x)&&x.start_s<=e.time_s&&x.end_s>=e.end_s);
    return linked?[e.time_s,e.end_s]:null;
  }
  function drawReconstruction(root,m,g,key,view) {
    const t=view.cursor, f=m.filter||{}, tracks=m.tracks;
    const allowed=id=>id===''?true:(!f.team||m.players.get(id)?.team_id===f.team)&&(!f.player||id===f.player);
    const inRange=n=>n.time>=f.from&&n.time<=f.to;
    let references=0, interpolated=0, gaps=0, shown=0;
    for(const [id,track] of tracks) {
      if(key==='V01'&&id!=='' || !allowed(id))continue;
      const eligible=n=>inRange(n)&&(key!=='V01'||!f.team||n.team===f.team);
      const nodes=track.nodes.filter(eligible);
      if(!nodes.length&&!track.holders?.some(p=>p.start_s<=t&&t<p.end_s))continue;
      const visibleSegments=track.segments.filter(s=>eligible(s.a)&&eligible(s.b));
      const local={...track,nodes,segments:visibleSegments};
      const p=trackAt(local,t);if(!p)continue;
      if(!p.point){gaps++;continue;}
      if(id===''&&f.team&&p.team!==f.team)continue;
      if(id===''&&f.player&&p.player!==f.player)continue;
      const ink=id===''?'#f8e9ae':color(m,m.players.get(id)?.team_id);
      if(view.trails)for(const {a,b} of visibleSegments) {
        if(t<=a.time)continue;
        const end=t>=b.time?b.point:trackAt({nodes:[a,b],segments:[{a,b}]},t)?.point;
        if(!end)continue;
        const x=g.point(a.point),y=g.point(end);
        line(root,x[0],x[1],y[0],y[1],{stroke:ink,'stroke-width':2,'stroke-dasharray':'5 5','stroke-opacity':.7});
      }
      if(view.originals)for(const n of nodes) {
        const xy=g.point(n.point);circle(root,xy[0],xy[1],3,{fill:ink,'fill-opacity':.6,stroke:'#181622'});
      }
      const xy=g.point(p.point),ref=p.kind==='reference';
      shown++;if(ref)references++;if(p.kind==='interpolated')interpolated++;
      const status=ref?'Referencia puntual':p.kind==='possession'?'Posesión explícita · estimación visual':
        p.kind==='sample'?(p.basis==='estimated'?'Muestra estimada':'Muestra observada'):'Interpolación visual';
      const title=(id===''?'Balón':rosterLabel(m,id))+' · '+status+' · '+time(p.time);
      if(id===''&&view.tracking){
        const carrier=p.player&&allowed(p.player)?trackAt(tracks.get(p.player),t):null;
        const shared=carrier?.point&&Math.hypot(carrier.point.x-p.point.x,carrier.point.y-p.point.y)<1e-6;
        mark(root,'circle',{cx:xy[0],cy:xy[1],r:shared?15:7,fill:shared?'none':ink,
          stroke:shared?ink:null,'stroke-width':shared?2:null,'stroke-dasharray':shared?'4 2':null},title,null);
      }
      else if(id===''&&p.kind==='possession')mark(root,'circle',{cx:xy[0],cy:xy[1],r:15,fill:'none',
        stroke:ink,'stroke-width':2,'stroke-dasharray':'4 2'},title,null);
      else if(id==='')mark(root,'circle',{cx:xy[0],cy:xy[1],r:8,fill:ink,'fill-opacity':ref?.35:1,
        stroke:p.kind==='sample'&&p.basis==='observed'?'#181622':'#fff',
        'stroke-width':2,'stroke-dasharray':p.kind==='sample'&&p.basis==='observed'?null:'3 2'},title,null);
      else playerGlyph(root,xy,m,id,null,ref,null,status+' · '+time(p.time));
      if(view.tracking&&id!==''&&tracks.carrierAt?.(t)===id&&!ref)
        circle(root,xy[0],xy[1],15,{fill:'none',stroke:'#f8e9ae','stroke-width':2,'stroke-dasharray':'4 2'});
      if(ref)append(root,'title',{},title);
    }
    label(root,380,472,'Reconstrucción aproximada · interpolada',{'text-anchor':'middle',fill:'#e5d8ff','font-weight':700});
    label(root,380,491,!shown&&view.tracking?'Sin muestras de tracking válidas en este instante':gaps?'Huecos o conflictos sin reconstruir · '+gaps:references?references+' referencias atenuadas · sin evidencia actual':
      interpolated?'Tramos visuales entre extremos registrados':'Muestras en el instante seleccionado',
      {'text-anchor':'middle','font-size':12});
  }
  function segment(root,a,b,c,dash=true) {
    line(root,a[0],a[1],b[0],b[1],{stroke:c,'stroke-width':2.5,'stroke-dasharray':dash?'6 5':null});
    circle(root,a[0],a[1],3,{fill:c});
    circle(root,b[0],b[1],4,{fill:'none',stroke:c,'stroke-width':2});
  }
  function movementLine(root,g,v,c) {
    const points=movementPoints(v);
    for(let i=1;i<points.length;i++)segment(root,g.point(points[i-1]),g.point(points[i]),c);
  }
  function rowTitle(m,r) {
    return (Number.isFinite(r.time)?time(r.time)+' · ':'')+(basisNames[r.basis]||'')+(r.team?' · '+teamName(m,r.team):'');
  }
  function describe(m,key,r) {
    const v=r.r, prefix=rowTitle(m,r);
    if (key==='V07'||key==='V17') return prefix+' · '+eventName(m,v)+' · '+v.description;
    if (key==='V02'||key==='V03'||key==='V04') return prefix+' · '+
      (v.from_player_id||v.to_player_id ? (v.from_player_id?playerLabel(m,v.from_player_id):'Jugador desconocido')+' → '+
        (v.to_player_id?playerLabel(m,v.to_player_id):'Jugador desconocido') : 'Pase')+
      (v.outcome?' · '+outcomeNames[v.outcome]:'');
    if (key==='V10') return prefix+' · '+v.result;
    if (key==='V14') return prefix+' · '+(r.ids.length?playerName(m,r.ids[0]):'Decisión');
    if (key==='V15') return prefix+' · Relación entre eventos';
    if (key==='V16') return prefix+' · '+v.observation;
    if (key==='V13') return prefix+' · '+(v.label||v.groups.map(g=>g.label).join(', '));
    if (key==='V11') return prefix+' · Espacio libre';
    if (key==='V12') return prefix+' · '+r.counts.map(([id,n])=>teamName(m,id)+': '+n).join(' / ');
    if (key==='V06') return prefix+' · '+playerName(m,v.player_id);
    if (key==='V18') return prefix+' · '+teamName(m,r.team);
    if (key==='V01'||key==='V09') return prefix+' · Balón';
    return prefix+' · '+(r.ids.length?playerName(m,r.ids[0]):names[key]);
  }
  function wrappedLines(value,max=42) {
    const words=String(value).split(/\s+/), lines=[]; let current='';
    for (let word of words) {
      while (word.length>max) { if(current){lines.push(current);current='';} lines.push(word.slice(0,max));word=word.slice(max); }
      if (current && (current+' '+word).length>max) {lines.push(current);current=word;} else current+=(current?' ':'')+word;
    }
    if(current) lines.push(current);
    return lines;
  }
  function wrappedLabel(value,width,fontSize) {
    // Match the SVG text font and wrap on measured width, not an assumed
    // character count (wide glyphs and long names must remain visible).
    const ctx=document.createElement('canvas').getContext('2d');
    if(!ctx)return wrappedLines(value,Math.floor(width/fontSize));
    ctx.font=fontSize+'px system-ui, sans-serif';
    const lines=[];let current='';
    for(const word of String(value).trim().split(/\s+/)) {
      if(current&&ctx.measureText(current+' '+word).width>width){lines.push(current);current='';}
      if(ctx.measureText(word).width<=width){current+=(current?' ':'')+word;continue;}
      for(const ch of Array.from(word)) {
        if(current&&ctx.measureText(current+ch).width>width){lines.push(current);current='';}
        current+=ch;
      }
    }
    if(current)lines.push(current);
    return lines;
  }
  function textLines(root,x,y,lines,opts={}) {
    lines.forEach((v,i)=>label(root,x,y+i*19,v,opts));
  }
  function comparisonField(m,key,r) {
    const events=key==='V14'?[m.events.get(r.r.event_id)]:[r.a,r.b];
    if(!events.some(e=>e?.location))return null;
    const root=baseSVG('Ubicaciones registradas'),g=pitchGeometry(m.d.coordinate_system);
    pitch(root,m);
    const placed=new Map();
    events.forEach((e,i)=>{
      if(!e?.location)return;
      const xy=g.point(e.location);
      const signature=xy.join(',');
      if(placed.has(signature)) {
        label(root,xy[0],xy[1]-16,'1 · 2',{'font-size':13,'text-anchor':'middle',fill:'#fff'});
        return;
      }
      placed.set(signature,true);
      circle(root,xy[0],xy[1],11,{fill:palette[i],stroke:'#fff','stroke-width':2});
      label(root,xy[0],xy[1]+4,i+1,{'font-size':12,'text-anchor':'middle',fill:'#181622','font-weight':700});
    });
    label(root,380,483,'Ubicaciones declaradas · sin trayectorias inferidas',{'text-anchor':'middle'});
    return root;
  }
  function draw(model,key,list,selected,activate,categoryPage=0,view={}) {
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
    if(view.sequence) {
      label(root,20,25,'Secuencia de pases · orden registrado',{'font-size':16});
      let y=43;
      list.forEach((r,i)=>{
        const a=r.r.from_player_id?playerName(m,r.r.from_player_id):'Origen desconocido',
          b=r.r.to_player_id?playerName(m,r.r.to_player_id):'Destino desconocido';
        const first=wrappedLines((i+1)+' · '+a+' → '+b,86);
        const second=wrappedLines((Number.isFinite(r.time)?time(r.time)+' · ':'')+teamName(m,r.team)+' · '+(outcomeNames[r.r.outcome]||'Resultado desconocido'),100);
        const h=14+19*(first.length+second.length);
        if(y+h>11950)return;
        const n=rect(root,12,y,736,h,{rx:5,fill:r===selected?'#483461':'#292338'});
        append(n,'title',{},a+' → '+b);
        mark(root,'circle',{cx:28,cy:y+18,r:8,fill:color(m,r.team)},a+' → '+b,selectMark(r));
        textLines(root,46,y+19,first,{'font-size':13});
        textLines(root,46,y+19+first.length*19,second,{'font-size':11});
        y+=h+5;
      });
      root.setAttribute('viewBox','0 0 760 '+Math.max(150,y+10));
      return root;
    }
    if (['V01','V02','V05','V06','V08','V09','V10','V11','V12','V13','V19'].includes(key)) field();
    if(view.reconstruction && (key==='V01'||key==='V19')) {
      drawReconstruction(root,m,g,key,view);return root;
    }
    if(key==='V19') {
      const r=selected||list[0];
      if(r) {
        if(r.kind==='tracking'){
          const visible=r.r.players.filter(p=>(!m.filter?.player||p.player_id===m.filter.player)&&
            (!m.filter?.team||m.players.get(p.player_id)?.team_id===m.filter.team));
          const carrier=visible.find(p=>p.player_id===r.r.carrier_id);
          for(const p of visible){
            const xy=g.point(p.point);playerGlyph(root,xy,m,p.player_id,selectMark(r),false,null,'Muestra estimada');
            if(p===carrier)circle(root,xy[0],xy[1],15,{fill:'none',stroke:'#f8e9ae','stroke-width':2,'stroke-dasharray':'4 2'});
          }
          if(r.r.ball&&(!m.filter?.player&&!m.filter?.team||carrier)){
            const xy=g.point(r.r.ball),shared=carrier&&Math.hypot(carrier.point.x-r.r.ball.x,carrier.point.y-r.r.ball.y)<1e-6;
            if(!shared)dot(root,xy,'#f8e9ae','Balón · tracking estimado',selectMark(r),true);
          }
        }
        if(r.kind==='ball')markDot(r,r.r.point,'#f8e9ae',9);
        if(r.kind==='snapshot')for(const p of r.r.players)playerGlyph(root,g.point(p.point),m,p.player_id,selectMark(r));
        if(r.kind==='movement'){movementLine(root,g,r.r,color(m,r.team));playerGlyph(root,g.point(movementPoints(r.r).at(-1)),m,r.r.player_id,selectMark(r));}
        if(r.kind==='pass'){segment(root,g.point(r.r.start),g.point(r.r.end),color(m,r.team));playerGlyph(root,g.point(r.r.start),m,r.r.from_player_id,selectMark(r),false,r.team);playerGlyph(root,g.point(r.r.end),m,r.r.to_player_id,selectMark(r),false,r.team);}
        if(r.kind==='shot')playerGlyph(root,g.point(r.r.origin),m,r.r.player_id,selectMark(r),false,r.team);
        label(root,380,483,'Referencia registrada · '+time(r.time),{'text-anchor':'middle'});
      }
      return root;
    }
    if(!list.length && ['V01','V02','V04','V05','V06','V09','V10','V11','V12','V13'].includes(key)) {
      label(root,380,483,'Sin registro anterior en el intervalo',{'text-anchor':'middle'});return root;
    }
    if((key==='V01'||key==='V05') && view.motion) {
      const t=view.cursor, snaps=view.records, isBall=key==='V01';
      const ctx={cameraConfirmed:true,coord:m.d.coordinate_system,evidence:rows(m.d,'evidence'),
        possessions:rows(m.d,'possession_intervals')};
      const visibleIds=new Set(snaps.map(r=>r.id));
      let drawnSegments=0, interpolated=false;
      function join(a,b,until) {
        if(!b || !visibleIds.has(b.id) || a.time_s>=until || b.time_s<=a.time_s)return;
        const end=Math.min(until,b.time_s), probe=(a.time_s+b.time_s)/2;
        const drawPart=(p,q,extra)=>{
          const valid=interpolate(a,b,probe,{...ctx,...extra,aPoint:p,bPoint:q});
          if(!valid)return;
          const target=end===b.time_s?q:interpolate(a,b,end,{...ctx,...extra,aPoint:p,bPoint:q});
          if(!target)return;
          const x=g.point(p),y=g.point(target);
          const ink=isBall?'#f8e9ae':color(m,m.players.get(extra.playerId)?.team_id);
          line(root,x[0],x[1],y[0],y[1],{stroke:ink,'stroke-width':2,'stroke-dasharray':'5 5','stroke-opacity':.8});
          drawnSegments++;if(end<b.time_s)interpolated=true;
        };
        if(isBall)drawPart(a.point,b.point,{});
        else for(const p of a.players) {
          if(m.filter.team && m.players.get(p.player_id)?.team_id!==m.filter.team || m.filter.player && p.player_id!==m.filter.player)continue;
          const q=b.players?.find(v=>v.player_id===p.player_id);
          if(q)drawPart(p.point,q.point,{player:true,playerId:p.player_id});
        }
      }
      if(view.interpolate)for(const r of snaps) {
        if(r.time>=t)break;
        join(r.r,m.neighbors.get(r.id),t);
      }
      const pointMark=(p,id,basis,current=false)=>{
        const xy=g.point(p), c=isBall?'#f8e9ae':color(m,m.players.get(id)?.team_id);
        circle(root,xy[0],xy[1],current?10:4,{fill:c,'fill-opacity':current?1:.42,
          stroke:basis==='observed'?'#181622':'#fff','stroke-dasharray':basis==='observed'?null:'3 2'});
        if(current&&!isBall) {
          const jersey=m.players.get(id)?.jersey;
          if(jersey!=null)label(root,xy[0]+12,xy[1]-8,'#'+jersey,{'font-size':13});
        }
      };
      for(const r of snaps) {
        if(r.time>t)break;
        if(isBall)pointMark(r.r.point,null,r.basis,r.time===t);
        else for(const p of r.r.players) {
          if(m.filter.team && m.players.get(p.player_id)?.team_id!==m.filter.team || m.filter.player && p.player_id!==m.filter.player)continue;
          pointMark(p.point,p.player_id,r.basis,r.time===t);
        }
      }
      if(view.interpolate && selected) {
        const a=selected.r,b=m.neighbors.get(a.id);
        if(b && a.time_s<t && visibleIds.has(b.id)) {
          if(isBall) {
            const p=interpolate(a,b,t,{...ctx,aPoint:a.point,bPoint:b.point});
            if(p){pointMark(p,null,'interpolated',true);interpolated=true;}
          } else for(const p of a.players) {
            if(m.filter.team && m.players.get(p.player_id)?.team_id!==m.filter.team || m.filter.player && p.player_id!==m.filter.player)continue;
            const q=b.players.find(v=>v.player_id===p.player_id);
            const v=interpolate({...a,playerIds:a.players.map(x=>x.player_id)},
              {...b,playerIds:b.players.map(x=>x.player_id)},t,{...ctx,player:true,playerId:p.player_id,aPoint:p.point,bPoint:q?.point});
            if(v){pointMark(v,p.player_id,'interpolated',true);interpolated=true;}
          }
        }
      }
      label(root,380,483,interpolated?'Posición interpolada · estimación visual':drawnSegments?'Muestras y tramos interpolados · estimación visual':selected?.time===t?'Muestra registrada':'Histórico registrado · sin posición actual',
        {'text-anchor':'middle',fill:'#e5d8ff'});
      return root;
    }
    if (key==='V01') {
      if(list.length) { const r=list.find(x=>x===selected)||list[0]; markDot(r,r.r.point,'#f8e9ae',10);
        label(root,380,483,'Muestra '+time(r.time)+' · '+basisNames[r.basis],{'text-anchor':'middle',fill:'#e5d8ff'}); }
    }
    if(key==='V02') for(const r of list) {
      const v=r.r,c=color(m,r.team),a=g.point(v.start),b=g.point(v.end);
      const interval=view.passAnimated?passInterval(m,r):null;
      const fraction=view.passAnimated && interval?Math.max(0,Math.min(1,(view.cursor-interval[0])/(interval[1]-interval[0]))):1;
      const end=[a[0]+(b[0]-a[0])*fraction,a[1]+(b[1]-a[1])*fraction];
      const layer=append(root,'g',{});
      if(view.passAnimated&&!interval)layer.setAttribute('opacity',String(Math.min(1,.15+Math.max(0,view.cursor-r.time)/.4)));
      segment(layer,a,end,c,v.outcome==='unsuccessful');
      const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy)||1;
      if(fraction>0)for(const sign of [-1,1])
        line(layer,end[0],end[1],end[0]-10*dx/len+sign*5*dy/len,end[1]-10*dy/len-sign*5*dx/len,{stroke:c,'stroke-width':2});
      playerGlyph(layer,a,m,v.from_player_id,selectMark(r),false,r.team);
      if(fraction===1)playerGlyph(layer,b,m,v.to_player_id,selectMark(r),false,r.team);
      label(layer,(a[0]+b[0])/2,(a[1]+b[1])/2-12,'Pase '+(m.data.V02.indexOf(r)+1),
        {'font-size':13,fill:'#fff','font-weight':700,'text-anchor':'middle'});
      mark(layer,'circle',{cx:end[0],cy:end[1],r:4,fill:c},describe(m,key,r),selectMark(r));
    }
    if (key==='V06'||key==='V10') for (const r of list) {
      const v=r.r, c=color(m,r.team);
      if(key==='V10') {
        if(v.destination) segment(root,g.point(v.origin),g.point(v.destination),c);
        playerGlyph(root,g.point(v.origin),m,v.player_id,selectMark(r),false,r.team);
        const xy=g.point(v.origin);
        const right=xy[0]>g.x+g.w*.8;
        label(root,xy[0]+(right?-12:12),xy[1]-10,['Remate',playerMarker(m,v.player_id)].filter(Boolean).join(' · '),{'font-size':13,fill:'#fff','text-anchor':right?'end':'start'});
      } else {
        movementLine(root,g,v,c);
        playerGlyph(root,g.point(movementPoints(v).at(-1)),m,v.player_id,selectMark(r));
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
          playerGlyph(root,xy,m,p.player_id,selectMark(r));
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
      if(view.network)field();
      else if(compact) root.setAttribute('viewBox','0 0 760 325');
      const center=compact?150:230;
      if(!view.network)circle(root,380,center,compact?118:175,{fill:'none',stroke:'#373048','stroke-width':1,'stroke-dasharray':'4 6'});
      const coords=view.network ? new Map([...view.network].map(([id,p])=>[id,g.point(p)])) : new Map(ids.map((id,i)=>[id,ids.length===1?[380,center]:
        ids.length===2?[200+i*360,center]:[380+245*Math.cos(2*Math.PI*i/ids.length-Math.PI/2),center+(compact?105:175)*Math.sin(2*Math.PI*i/ids.length-Math.PI/2)]]));
      for(const r of list) {const k=r.ids.join('|');if(!counts.has(k))counts.set(k,[]);counts.get(k).push(r);}
      for(const rs of counts.values()) {
        const r=rs[0],a=coords.get(r.ids[0]),b=coords.get(r.ids[1]); if(!a||!b)continue;
        if(r.ids[0]===r.ids[1]) mark(root,'circle',{cx:a[0]+12,cy:a[1]-10,r:11,fill:'none',
          stroke:color(m,r.team),'stroke-width':3},playerLabel(m,r.ids[0])+' · '+rs.length+' pases',selectMark(r));
        else {
          const c=color(m,r.team), dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy)||1,ux=dx/len,uy=dy/len;
          mark(root,'line',{x1:a[0],y1:a[1],x2:b[0],y2:b[1],stroke:c,'stroke-width':Math.min(10,2+rs.length),'stroke-opacity':.7},
            playerName(m,r.ids[0])+' → '+playerName(m,r.ids[1])+' · '+rs.length+' pases',selectMark(r));
          const x=b[0]-ux*14,y=b[1]-uy*14;
          line(root,x,y,x-ux*9-uy*5,y-uy*9+ux*5,{stroke:c,'stroke-width':2});
          line(root,x,y,x-ux*9+uy*5,y-uy*9-ux*5,{stroke:c,'stroke-width':2});
        }
        if(rs.length>1) label(root,(a[0]+b[0])/2,(a[1]+b[1])/2-5,rs.length,{'text-anchor':'middle',fill:'#fff'});
      }
      for(const id of ids) {const p=coords.get(id),r=list.find(v=>v.ids.includes(id));
        playerGlyph(root,p,m,id,r?selectMark(r):null);}
      label(root,380,view.network?483:compact?304:454,view.network?'Posición media observada · grosor = frecuencia':'Red de pases · '+list.length+' pases mostrados',{'text-anchor':'middle'});
      if(view.network && view.exporting) {
        let y=515;
        for(const id of ids) {
          const ls=wrappedLines(rosterLabel(m,id),90);
          if(y+ls.length*19>11950)break;
          textLines(root,25,y,ls,{'font-size':13});y+=ls.length*19+3;
        }
        root.setAttribute('viewBox','0 0 760 '+(y+12));
      }
    }
    if (key==='V04') {
      const coord=m.d.coordinate_system;
      const distances=list.map(r=>{const a=r.r.start,b=r.r.end;return Math.hypot((a.x-b.x)*(coord.system==='metres'?1:coord.length_m/100),(a.y-b.y)*(coord.system==='metres'?1:coord.width_m/100));});
      const max=Math.max(1,...distances), height=Math.max(190,85+list.length*40);
      root.setAttribute('viewBox','0 0 760 '+height);
      label(root,190,17,'Distancia entre extremos (m)'); line(root,190,45,700,45);
      for(const f of [0,.5,1]) label(root,190+510*f,39,fmt(max*f),{'text-anchor':'middle','font-size':12});
      list.forEach((r,i)=>{const y=60+i*40; label(root,178,y+15,time(r.time),{'text-anchor':'end','font-size':12});
        if(distances[i]===0) dot(root,[190,y+10],color(m,r.team),'0 m',selectMark(r),false,4);
        else mark(root,'rect',{x:190,y,width:510*distances[i]/max,height:21,rx:5,fill:color(m,r.team)},fmt(distances[i])+' m',selectMark(r));
        label(root,Math.min(706,195+510*distances[i]/max),y+15,fmt(distances[i]),{'font-size':12,fill:'#fff'});});
    }
    if (key==='V07'||key==='V16') {
      const left=key==='V07'?250:165,right=720, span=Math.max(m.limit,1), px=t=>left+(right-left)*t/span;
      const rows=list.map((r,i)=>{
        const n=(view.records?.indexOf(r)??i)+1;
        const lines=key==='V07'?wrappedLabel(eventName(m,r.r),left-30,13):['Evidencia '+n];
        return {r,lines,height:Math.max(39,lines.length*19+12)};
      });
      const height=Math.max(180,85+rows.reduce((n,r)=>n+r.height,0));
      root.setAttribute('viewBox','0 0 760 '+height);
      label(root,left,18,'Tiempo del archivo (s)',{'font-size':13});
      for(const f of [0,.25,.5,.75,1]) {const x=px(m.limit*f);line(root,x,34,x,height-22,{stroke:'#423b53','stroke-dasharray':'3 4'});
        label(root,x,31,fmt(m.limit*f),{'text-anchor':'middle','font-size':11});}
      let y=48;
      for(const {r,lines,height:rowHeight} of rows) {
        const barY=y+(rowHeight-39)/2;
        textLines(root,left-10,y+15,lines,{'text-anchor':'end','font-size':13});
        const end=Number.isFinite(r.end)?r.end:r.time, x=px(Math.min(r.time,end)), w=Math.abs(px(end)-px(r.time));
        if(w>0) mark(root,'rect',{x,y:barY,width:Math.max(3,w),height:21,rx:5,fill:color(m,r.team),'fill-opacity':r===selected?1:.75},describe(m,key,r),selectMark(r));
        else dot(root,[x,barY+10],color(m,r.team),describe(m,key,r),selectMark(r),r.basis==='estimated',6);
        y+=rowHeight;
      }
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
      const left=265, barWidth=440;
      const rows=entries.map(([id,n])=>{
        const name=m.types.get(id)?.label||'Evento';
        const lines=wrappedLabel(name+' ('+n+')',left-30,15);
        return {id,n,name,lines,height:Math.max(42,lines.length*19+12)};
      });
      const strip=55+rows.reduce((n,r)=>n+r.height,0), height=Math.max(180,strip+80);
      root.setAttribute('viewBox','0 0 760 '+height);
      label(root,left,20,'Eventos observados en la muestra (n)');
      let y=36;
      for(const {id,n,name,lines,height:rowHeight} of rows) {
        textLines(root,left-15,y+16,lines,{'text-anchor':'end','font-size':15});
        const r=list.find(v=>v.r.type_id===id);
        mark(root,'rect',{x:left,y:y+(rowHeight-42)/2,width:barWidth*n/max,height:23,rx:5,fill:palette[0]},name+' ('+n+')',selectMark(r));
        y+=rowHeight;
      }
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
        const fieldView=comparisonField(m,key,r);
        const top=fieldView?510:0;
        if(fieldView)for(const child of [...fieldView.childNodes])root.append(child);
        const v=r.r, left=key==='V14'?v.actual:eventName(m,r.a)+' · '+time(r.a.time_s);
        const right=key==='V14'?v.alternative:eventName(m,r.b)+' · '+time(r.b.time_s);
        const ll=wrappedLines(left,35), rr=wrappedLines(right,35);
        const bottom=top+80+19*Math.max(ll.length,rr.length);
        const relation=key==='V15'?wrappedLines(v.relation,90):[];
        root.setAttribute('viewBox','0 0 760 '+(bottom+75+relation.length*19));
        rect(root,20,top+28,345,bottom-top-28,{rx:12,fill:'#292338',stroke:'#66548a'});
        rect(root,395,top+28,345,bottom-top-28,{rx:12,fill:'#30243b',stroke:'#795b82'});
        label(root,36,top+51,key==='V14'?'ACCIÓN DECLARADA':'EVENTO DE ORIGEN',{'font-size':12,fill:'#c9afff','font-weight':700});
        label(root,411,top+51,key==='V14'?'ALTERNATIVA HIPOTÉTICA':'EVENTO RELACIONADO',{'font-size':12,fill:'#f2b5dc','font-weight':700});
        textLines(root,36,top+79,ll);textLines(root,411,top+79,rr);
        if(key==='V15') {label(root,380,bottom+23,'Relación interpretativa',{'text-anchor':'middle',fill:'#cfb7ff'});textLines(root,36,bottom+48,relation);}
        else label(root,380,bottom+25,'Alternativa hipotética · '+time(r.time),{'text-anchor':'middle'});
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
      'font-family','font-weight','text-anchor','d','opacity']);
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
    const b=html('button',cls||'secondary',text);b.type='button';b.dataset.focus=text;b.addEventListener('click',click);return b;
  }
  function selectField(parent,title,options,value,change) {
    const l=html('label','',title), s=html('select');
    for(const [id,name] of options) s.append(new Option(name,id));
    s.dataset.focus=title;s.value=value; s.addEventListener('change',()=>change(s.value)); l.append(s);parent.append(l);return s;
  }
  function render(host,d,flags,options={}) {
    host.replaceChildren();
    const saved=options.saved || {};
    const baseModel=options.model || build(d,flags,options.duration);
    let model={...baseModel};
    const available=Object.keys(names).filter(k=>
      (flags?.[k] && model.data[k].length) || (k==='V08' && flags?.V03 && model.passSequence.length));
    if(!available.length) {host.append(html('p','chart-note','No hay visualizaciones con evidencia suficiente.'));return null;}
    if(saved.filter) model=build(d,flags,options.duration,saved.filter);
    let key=available.includes(saved.key)?saved.key:available[0];
    const filter={team:'',player:'',from:0,to:model.limit,...(saved.filter||{})};
    const playerTeams=new Map([...model.players].map(([id,p])=>[id,p.team_id]));
    let selected=saved.selected||'', page=saved.page||0, categoryPage=saved.categoryPage||0, follow=saved.follow ?? false, playing=false, animation=null, started=0, offset=0;
    let loop=!!saved.loop, interpolation=!!saved.interpolation, cameraConfirmed=!!saved.cameraConfirmed;
    let densityMode=saved.densityMode || '', ordinal=-1;
    let cursor=Number.isFinite(saved.cursor)?saved.cursor:(options.currentTime?.()||0);
    let currentSVG=null, currentList=[], selectedRecord=null, lastTime=options.currentTime?.()||0, expanded=false, dialog=null;
    let filtersOpen=false; // Advanced range filters remain collapsed until explicitly opened.
    const shell=html('section','tac-workspace');host.append(shell);
    const head=html('div','tac-head'), intro=html('div');
    intro.append(html('div','tac-kicker','ANÁLISIS TÁCTICO'),html('h2','','Visualizaciones'));
    head.append(intro,html('span','tac-count',available.length+' / 19 disponibles'));shell.append(head);
    const nav=html('div','tac-nav');nav.setAttribute('aria-label','Grupos de visualizaciones');shell.append(nav);
    const tabs=html('div','tac-tabs');tabs.setAttribute('aria-label','Visualizaciones del grupo');shell.append(tabs);
    const body=html('div','tac-body');shell.append(body);
    let mode=saved.mode||defaultMode(key), speed=[.5,1,1.5,2].includes(saved.speed)?saved.speed:1;
    const hasTracking=rows(d,'tracking_samples').some(s=>s.ball||s.players?.length);
    let trails=saved.trails!==false, originals=!!saved.originals, tracking=!!saved.tracking && hasTracking;
    const rootGroup=k=>groups.findIndex(g=>g[1].includes(k));
    let group=rootGroup(key);
    function save(notify=true) {
      Object.assign(saved,{key,filter:{team:filter.team,player:filter.player,from:filter.from,to:filter.to},selected,cursor,follow,
        loop,interpolation,cameraConfirmed,densityMode,page,categoryPage,mode,speed,trails,originals,tracking});
      if(notify && shell.isConnected) shell.dispatchEvent(new CustomEvent('clip-chart-change',{bubbles:true}));
    }
    function stop() {playing=false;if(animation!==null)cancelAnimationFrame(animation);animation=null;}
    // WebKit can clamp the scroll offset during replaceChildren(), before the
    // replacement chart has its final height. Restore after layout and focus,
    // keeping the interacted control at its previous viewport position when possible.
    // Synchronous and local to redraws: never intercept manual or explicit navigation.
    let preservingScroll=false;
    function preserveScroll(action, anchor=document.activeElement) {
      const scroll=shell.closest('.tac-dialog')||shell.closest('.workspace');
      if(!scroll||options.exporting||preservingScroll)return action();
      const oldScroll=scroll.scrollTop, bounds=scroll.getBoundingClientRect();
      const rect=anchor&&shell.contains(anchor)?anchor.getBoundingClientRect():null;
      const visible=rect&&rect.bottom>bounds.top&&rect.top<bounds.bottom;
      const focusKey=visible?anchor.dataset.focus:null;
      const ariaKey=visible?anchor.getAttribute('aria-label'):null;
      preservingScroll=true;
      try {return action();}
      finally {
        const replacement=visible&&(anchor.isConnected&&shell.contains(anchor)?anchor:
          [...shell.querySelectorAll('[data-focus], [aria-label]')].find(n=>
            focusKey?n.dataset.focus===focusKey:ariaKey&&n.getAttribute('aria-label')===ariaKey));
        // Read the final geometry first so WebKit completes its reflow/clamping.
        const finalTop=replacement?replacement.getBoundingClientRect().top:NaN;
        const max=Math.max(0,scroll.scrollHeight-scroll.clientHeight);
        const wanted=Number.isFinite(finalTop)?scroll.scrollTop+finalTop-rect.top:oldScroll;
        scroll.scrollTop=Math.max(0,Math.min(max,wanted));
        preservingScroll=false;
      }
    }
    function navDraw() {
      nav.replaceChildren();tabs.replaceChildren();
      groups.forEach(([name,keys],i)=>{
        const b=button(name,'tac-group',()=>{const next=keys.find(k=>available.includes(k));
          if(next)choose(next,b,i);});
        b.dataset.focus='group-'+i;b.disabled=!keys.some(k=>available.includes(k));
        b.setAttribute('aria-pressed',String(i===group));nav.append(b);
      });
      for(const k of groups[group][1]) {
        const b=button(k==='V08'&&model.passSequence.length?'Secuencia de pases':names[k],'tac-tab',()=>choose(k,b));
        b.dataset.focus='chart-'+k;b.disabled=!available.includes(k);b.setAttribute('aria-pressed',String(k===key));
        if(b.disabled) {
          b.title=k==='V04' && !['known','assumed'].includes(d.coordinate_system?.scale)
            ? 'No disponible · escala desconocida' : 'Sin evidencia dibujable';
          if(k==='V04') b.textContent+=' · N/A';
        }
        tabs.append(b);
      }
    }
    function choose(k,anchor,focusGroup=null) {
      if(!available.includes(k))return;
      preserveScroll(()=>{
        stop();key=k;mode=defaultMode(k);group=rootGroup(k);selected='';page=0;categoryPage=0;filter.team='';filter.player='';navDraw();drawBody();
        const active=focusGroup===null?tabs.querySelector('[aria-pressed=true]'):
          nav.querySelector('[data-focus="group-'+focusGroup+'"]');
        active?.focus({preventScroll:true});
      },anchor);
    }
    function recordKey(r) {return r.id+'@'+r.time+'@'+(r.snap?.id||'');}
    function canSeek(t) {return !!options.canSeek?.(t);}
    function seek(t) {if(canSeek(t)){if(dialog)toggleExpand();options.seek?.(t);}}
    function showEvidence(id) {if(dialog)toggleExpand();options.evidence?.(id);}
    function drawBody() {return preserveScroll(drawBodyContents);}
    function drawBodyContents() {
      const focusKey=body.contains(document.activeElement)?document.activeElement.dataset.focus:null;
      const restoreFocus=()=>{if(focusKey) body.querySelectorAll('[data-focus]').forEach(n=>{
        if(n.dataset.focus===focusKey)n.focus({preventScroll:true});
      });};
      body.replaceChildren();model.filter={...filter,playerTeams};
      const filteredPasses=filterRecords(model.passSequence,model.filter,'V03');
      const network=model.passSequence.every(r=>Number.isFinite(r.time))?passNetwork(filteredPasses,d,filter):null;
      const sequence=(key==='V03'&&!network)||(key==='V08'&&model.passSequence.length && densityMode!=='density');
      const source=sequence?model.passSequence:key==='V19'?
        model.data[key].filter(r=>tracking?r.kind==='tracking':r.kind!=='tracking'):model.data[key];
      const orderOnly=source.length>0 && source.some(r=>!Number.isFinite(r.time));
      currentList=orderOnly?source.filter(r=>(!filter.team||r.team===filter.team)&&(!filter.player||r.ids.includes(filter.player))):
        filterRecords(source,model.filter,key);
      const matching=currentList.find(r=>recordKey(r)===selected);
      selectedRecord=matching||currentList[0]||null;selected=selectedRecord?recordKey(selectedRecord):'';
      save();
      const title=html('div','tac-chart-head'), text=html('div');
      text.append(html('h3','',sequence?'Secuencia de pases':key==='V08'?'Densidad de acciones':names[key]),html('p','tac-description',
        sequence?'Pases registrados en orden. Los extremos desconocidos permanecen sin identificar.':
        key==='V03'?'Posiciones medias observadas. Se requieren tres pases, dos conexiones y dos posiciones observadas por jugador. El grosor indica frecuencia.':descriptions[key]));
      const expand=button(expanded?'Cerrar ampliación':'Ampliar','tac-quiet',()=>toggleExpand());
      title.append(text,expand);body.append(title);
      const filterPanel=html('details','tac-filter-panel');filterPanel.open=filtersOpen;
      filterPanel.append(html('summary','','Filtros'));
      filterPanel.addEventListener('toggle',()=>{if(filterPanel.isConnected)filtersOpen=filterPanel.open;});
      const controls=html('div','tac-filters');filterPanel.append(controls);body.append(filterPanel);
      if(['V01','V19','V02'].includes(key)) {
        const hasContinuous=key==='V19'&&hasTracking || [...model.tracks].some(([id,track])=>(key==='V19'||id==='')&&track.segments.length);
        const modes=key==='V02'?[['static','Mapa estático'],['animated','Animado']]:
          [...(hasContinuous?[['approximate','Reconstrucción aproximada']]:[]),['discrete','Registros individuales']];
        const chosen=modes.some(([v])=>v===mode)?mode:modes[0][0];
        mode=chosen;
        const modeControls=html('div','tac-motion-options');body.insertBefore(modeControls,filterPanel);
        selectField(modeControls,'Modo de vista',modes,chosen,v=>{mode=v;stop();selected='';drawBody();});
        if(key!=='V02'&&chosen==='approximate')for(const [name,value,change] of [
          ['Mostrar trayectorias',trails,v=>trails=v],['Mostrar puntos originales',originals,v=>originals=v]]) {
          const l=html('label','tac-check'),c=html('input');c.type='checkbox';c.checked=value;
          c.addEventListener('change',()=>{change(c.checked);paint();save();});l.append(c,document.createTextNode(name));modeControls.append(l);
        }
        if(key==='V19'){
          const l=html('label','tac-check'),c=html('input');c.type='checkbox';c.checked=tracking;
          c.disabled=!hasTracking;c.dataset.focus='tracking-source';
          c.addEventListener('change',()=>{tracking=c.checked;stop();selected='';drawBody();});
          l.append(c,document.createTextNode('Mostrar tracking'));modeControls.append(l);
          modeControls.append(html('p','tac-hint',c.disabled?'Sin muestras de tracking.':
            tracking?'Fuente · tracking estimado por perspectiva.':'Fuente · reconstrucción interpretativa.'));
        }
        if(key==='V02'&&chosen==='animated')modeControls.append(html('p','tac-hint',
          'Sin intervalo respaldado, la aparición es un efecto visual sin duración de vuelo.'));
      }
      const teamIds=new Set(), playerIds=new Set();
      for(const r of source) {
        if(r.team)teamIds.add(r.team);
        for(const id of r.ids) {playerIds.add(id);if(playerTeams.get(id))teamIds.add(playerTeams.get(id));}
      }
      if(!teamIds.has(filter.team))filter.team='';
      if(!playerIds.has(filter.player))filter.player='';
      if(teamIds.size) selectField(controls,'Equipo',[['','Todos'],...[...teamIds].map(id=>[id,teamName(model,id)])],filter.team,
        v=>{filter.team=v;filter.player='';selected='';page=0;stop();drawBody();});
      if(playerIds.size) selectField(controls,'Jugador',[['','Todos'],...[...playerIds].map(id=>[id,playerName(model,id)])],filter.player,
        v=>{filter.player=v;selected='';page=0;stop();drawBody();});
      if(!orderOnly && model.limit>0) {
        const range=html('div','tac-range-filter'), caption=html('span','',time(filter.from)+' – '+time(filter.to));
        const track=html('div','tac-range-track');
        for(const [field,label] of [['from','Inicio del intervalo'],['to','Fin del intervalo']]) {
          const input=html('input');input.type='range';input.min='0';input.max=String(model.limit);input.step='any';
          input.value=String(filter[field]);input.dataset.focus=field;input.setAttribute('aria-label',label);
          input.addEventListener('input',()=>{
            const n=Number(input.value);
            filter[field]=field==='from'?Math.min(n,filter.to):Math.max(n,filter.from);
            input.value=String(filter[field]);caption.textContent=time(filter.from)+' – '+time(filter.to);
          });
          input.addEventListener('change',()=>{model=build(d,flags,options.duration,filter);selected='';page=0;stop();drawBody();});
          track.append(input);
        }
        range.append(caption,track);controls.append(range);
      }
      if(key==='V08' && model.passSequence.length) {
        selectField(controls,'Vista',[['sequence','Secuencia de pases'],...(flags?.V08?[['density','Densidad de acciones']]:[])],
          sequence?'sequence':'density',v=>{densityMode=v;selected='';page=0;stop();drawBody();});
      }
      controls.append(button('Restablecer','tac-quiet',()=>{filter.team='';filter.player='';filter.from=0;filter.to=model.limit;
        model=build(d,flags,options.duration,filter);selected='';page=0;stop();drawBody();}));
      if(model.truncated.has(key)) body.append(html('p','tac-hint','Se muestran hasta 2000 coincidencias. Reduce el intervalo para consultar otras.'));
      if(!currentList.length && key!=='V18') {
        body.append(html('p','tac-empty','Ningún registro coincide con estos filtros.'));currentSVG=null;restoreFocus();return;
      }
      if(!currentList.length) body.append(html('p','tac-empty','Ningún intervalo asignado coincide con estos filtros.'));
      const legend=html('div','tac-legend');
      for(const [id] of model.teams) if(teamIds.has(id) && ['V02','V03','V04','V05','V06','V07','V09','V10','V11','V12','V13','V18','V19'].includes(key)) {
        const item=html('span','tac-legend-item'),sw=html('i','tac-swatch');sw.style.backgroundColor=color(model,id);
        item.append(sw,document.createTextNode(teamName(model,id)));
        if(key==='V09') item.append(document.createTextNode(model.teams.get(id)?.attack_direction==='increasing_x'?' →':' ←'));
        legend.append(item);
      }
      if(key==='V01'||key==='V19') {const item=html('span','tac-legend-item'),sw=html('i','tac-swatch');sw.style.backgroundColor='#f8e9ae';item.append(sw,document.createTextNode('Balón'));legend.append(item);}
      const bases=[...new Set(currentList.map(r=>r.basis))];
      for(const basis of bases) {
        const item=html('span','tac-legend-item'), sw=html('i','tac-basis '+basis);
        item.append(sw,document.createTextNode(basisNames[basis]||basis));legend.append(item);
      }
      if(key==='V02') legend.append(html('span','tac-legend-item','Línea continua · completado / discontinua · no completado'));
      if(key==='V06') legend.append(html('span','tac-legend-item','Línea discontinua · extremos declarados'));
      if(key==='V10') legend.append(html('span','tac-legend-item','● Ejecutor y origen · Línea al destino cuando se conoce'));
      if(key==='V08') legend.append(html('span','tac-legend-item','Celdas vacías · sin eventos ubicados en la muestra'));
      if(key==='V11'||key==='V12') legend.append(html('span','tac-legend-item','Contorno discontinuo · región aproximada'));
      if(key==='V18') {const item=html('span','tac-legend-item');item.append(html('i','tac-basis unknown'),document.createTextNode('Sin asignar'));legend.append(item);}
      body.append(legend);
      const metrics=html('div','tac-metrics');body.append(metrics);
      const stage=html('div','tac-stage');if(['V01','V02','V05','V06','V08','V09','V10','V11','V12','V13','V14','V15','V19'].includes(key)&&!sequence)stage.classList.add('tac-pitch');stage.tabIndex=-1;stage.setAttribute('aria-label','Gráfico');body.append(stage);
      const chartPages=html('div','tac-pages');body.append(chartPages);
      const continuous=['V01','V19'].includes(key)&&mode==='approximate' || key==='V02'&&mode==='animated';
      const sampleKey=!aggregate(key,sequence,mode);
      const discrete=sampleKey&&!continuous;
      const transport=html('div','tac-transport');
      const hint=html('p','tac-hint');hint.setAttribute('role','status');
      const inspector=html('div','tac-inspector');
      if(sampleKey) body.insertBefore(transport,chartPages);
      body.append(hint,inspector);
      const pageSize=key==='V04'||key==='V07'||key==='V16'?8:40;
      const pageCount=Math.max(1,Math.ceil(currentList.length/pageSize));page=Math.min(page,pageCount-1);
      const categoryCount=key==='V17'?Math.ceil(new Set(currentList.map(r=>r.r.type_id)).size/12):1;
      categoryPage=Math.min(categoryPage,Math.max(0,categoryCount-1));
      let slider, clock, sampleStatus, prev, next, playButton, check, loopCheck;
      const clamp=t=>Math.max(filter.from,Math.min(filter.to,t));
      function lookup(t, requested=-1) {
        if(orderOnly)return currentList[Math.max(0,Math.min(currentList.length-1,Math.round(t)))]||null;
        if(requested>=0)return currentList[requested]||null;
        if(discrete) {
          if(requested>=0)return currentList[requested]||null;
          return currentList.reduce((best,r)=>!best||Math.abs(r.time-t)<Math.abs(best.time-t)?r:best,null);
        }
        const last=currentList[currentList.length-1];
        if(!last || t>Math.max(last.time,Number.isFinite(last.end)?last.end:last.time))return null;
        for(let i=currentList.length-1;i>=0;i--) {
          const r=currentList[i];
          if(r.time<=t && (r.time>=filter.from || Number.isFinite(r.end) && r.end>=filter.from)) {
            if(['V06','V11','V12','V13','V16'].includes(key)) {
              const end=['V12','V13'].includes(key)?r.r.end_s:r.end;
              if(Number.isFinite(end) && t>end)return null;
            }
            return r;
          }
        }
        return null;
      }
      function indexBefore(t) {
        for(let i=currentList.length-1;i>=0;i--)if(currentList[i].time<=t)return i;
        return -1;
      }
      function activate(r) {
        stop();selectedRecord=r;selected=recordKey(r);
        if(sampleKey) {follow=false;cursor=orderOnly?currentList.indexOf(r):clamp(r.time);ordinal=currentList.indexOf(r);updateTransport();}
        save();paint();
      }
      function paint() {return preserveScroll(paintContents);}
      function paintContents() {
        const stageFocused=stage.contains(document.activeElement);
        const inspectorFocused=inspector.contains(document.activeElement);
        const focusKey=(stage.contains(document.activeElement)||inspector.contains(document.activeElement)||chartPages.contains(document.activeElement))
          ? document.activeElement.dataset.focus || document.activeElement.getAttribute('aria-label') : null;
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
        const past=sampleKey?currentList.filter((r,i)=>orderOnly?i<=ordinal:r.time<=cursor):currentList;
        const single=['V01','V05','V06','V10','V11','V12','V13','V14','V15','V19'].includes(key) && !continuous;
        const progressive=key==='V02'&&continuous||sequence;
        const windowStart=Math.max(0,Math.floor(Math.max(0,ordinal)/pageSize)*pageSize);
        let visible=single?(selectedRecord?[selectedRecord]:[]):progressive&&sampleKey?past:
          ['V07','V16'].includes(key)?currentList.slice(windowStart,windowStart+pageSize):currentList;
        if(key==='V04'&&!options.exporting)visible=visible.slice(-12);
        if(options.exporting && !['V03','V17','V18'].includes(key) && visible.length>200)
          visible=visible.slice(-200);
        const filteredNetwork=key==='V03'&&!sequence?network:null;
        if(key==='V02'&&continuous)visible=currentList.filter(r=>r.time<=cursor);
        currentSVG=draw(key==='V19'&&tracking?{...model,tracks:model.trackingTracks}:model,key,filteredNetwork?visible.filter(r=>r.basis==='observed'&&r.ids.every(id=>filteredNetwork.has(id))):visible,
          selectedRecord,activate,categoryPage,{sequence,network:filteredNetwork,motion:false,cursor,exporting:!!options.exporting,
            records:options.exporting?currentList.filter(r=>r.time<=cursor).slice(-200):currentList,
            interpolate:interpolation&&cameraConfirmed,reconstruction:continuous&&['V01','V19'].includes(key),
            passAnimated:key==='V02'&&continuous,trails,originals,tracking:key==='V19'&&tracking});
        const existingSequence=stage.querySelector('.tac-sequence');
        if(!sequence || !existingSequence)stage.replaceChildren();
        if(sequence) {
          if(!existingSequence) {
            const list=html('ol','tac-sequence');
            currentList.forEach((r,i)=>{
              const row=html('li'), b=button('', 'tac-sequence-row',()=>goRecord(i));
              b.dataset.focus='sequence-'+recordKey(r);
              const a=r.r.from_player_id?playerName(model,r.r.from_player_id):'Origen desconocido';
              const z=r.r.to_player_id?playerName(model,r.r.to_player_id):'Destino desconocido';
              b.append(html('strong','',a+' → '+z),html('span','',
                [Number.isFinite(r.time)?time(r.time):'Orden '+(i+1),teamName(model,r.team),outcomeNames[r.r.outcome]||'Resultado desconocido'].join(' · ')));
              row.append(b);list.append(row);
            });
            stage.append(list);
          }
          for(const [i,b] of [...stage.querySelectorAll('.tac-sequence-row')].entries())
            b.setAttribute('aria-pressed',String(currentList[i]===selectedRecord));
        } else
        if((key==='V14'||key==='V15') && selectedRecord) {
          const r=selectedRecord, card=html('div','tac-comparison');
          const entries=key==='V14'
            ? [['Acción real declarada',r.r.actual],['Alternativa hipotética',r.r.alternative]]
            : [['1 · Evento de origen',eventName(model,r.a)+' · '+time(r.a.time_s)+' · '+r.a.description],
               ['2 · Evento relacionado',eventName(model,r.b)+' · '+time(r.b.time_s)+' · '+r.b.description]];
          for(const [title,value] of entries) {
            const part=html('div','tac-comparison-part');
            part.append(html('strong','',title),html('p','',value));card.append(part);
          }
          if(key==='V15') card.append(html('p','tac-relation',r.r.relation));
          const field=comparisonField(model,key,r);if(field)stage.append(field);
          stage.append(card);
        } else stage.append(currentSVG);
        if(!sequence && ['V03','V05','V12','V13'].includes(key) && currentList.length) {
          const ids=key==='V03'?[...filteredNetwork.keys()]:[...new Set(currentList.flatMap(r=>r.ids))]
            .filter(id=>(!filter.team||playerTeams.get(id)===filter.team)&&(!filter.player||id===filter.player));
          const roster=html('div','tac-roster');
          for(const id of ids)roster.append(html('span','',
            rosterLabel(model,id)));
          stage.append(roster);
        }
        if(['V07','V16'].includes(key)) {
          const roster=html('div','tac-roster');
          currentList.forEach((r,i)=>roster.append(html('span','',
            (key==='V16'?'Evidencia '+(i+1)+' · ':'')+describe(model,key,r))));
          stage.append(roster);
        }
        chartPages.replaceChildren();
        if(categoryCount>1) {
          const prev=button('Tipos anteriores','tac-quiet',()=>{categoryPage--;paint();save();});
          const next=button('Tipos siguientes','tac-quiet',()=>{categoryPage++;paint();save();});
          prev.disabled=categoryPage===0;next.disabled=categoryPage===categoryCount-1;
          chartPages.append(prev,html('span','',categoryPage+1+' / '+categoryCount),next);
        }
        stage.onpointerover=e=>{const t=e.target.closest?.('[aria-label]');if(t&&t!==currentSVG)hint.textContent=t.getAttribute('aria-label');};
        stage.onfocusin=e=>{const t=e.target.closest?.('[aria-label]');if(t&&t!==currentSVG)hint.textContent=t.getAttribute('aria-label');};
        hint.textContent=sampleKey?'':selectedRecord?describe(model,key,selectedRecord):'';
        renderInspector();
        if(open) inspector.querySelector('.tac-record-list').open=true;
        if(focusKey) {
          const match=[...shell.querySelectorAll('[data-focus], [aria-label]')].find(n=>n.dataset.focus===focusKey||n.getAttribute('aria-label')===focusKey);
          if(match) match.focus({preventScroll:true});
          else if(stageFocused) stage.focus({preventScroll:true});
          else if(inspectorFocused && sampleKey) slider.focus({preventScroll:true});
        }
      }
      function updateTransport() {
        if(!sampleKey)return;
        slider.value=String(orderOnly||discrete?Math.max(0,ordinal):clamp(cursor));
        clock.textContent=orderOnly?(ordinal+1)+' de '+currentList.length:discrete?
          (ordinal+1)+' de '+currentList.length+' · '+time(currentList[ordinal].time):
          time(cursor)+' / '+time(model.limit)+' · '+(selectedRecord?currentList.indexOf(selectedRecord)+1:'—')+' de '+currentList.length;
        check.checked=follow && !!options.verified?.();
        playButton.textContent=playing?'Ⅱ Pausar':'▶ Reproducir';
        prev.disabled=discrete?ordinal<=0:ordinal<0 || (ordinal===0 && (orderOnly || cursor<=currentList[0].time));
        next.disabled=ordinal>=currentList.length-1;
        sampleStatus.textContent=discrete?'Registro seleccionado · '+(orderOnly?'sin tiempo disponible':time(currentList[ordinal].time)):
          orderOnly?'Orden del informe · sin tiempos disponibles.':
          cursor<filter.from||cursor>filter.to?'Fuera del intervalo filtrado.':selectedRecord
          ? 'Último registro '+time(selectedRecord.time)+(cursor>selectedRecord.time?' · desfase '+time(cursor-selectedRecord.time):' · instante registrado')+' · '+(basisNames[selectedRecord.basis]||'')
          : 'Sin registro válido en este instante.';
      }
      function setCursor(t,requested=-1) {
        const oldCursor=cursor;cursor=t;
        const r=lookup(t,requested), old=selectedRecord;
        ordinal=orderOnly?Math.round(t):requested>=0?requested:discrete?currentList.indexOf(r):indexBefore(t);
        if(discrete&&r)cursor=r.time;
        selectedRecord=r;selected=r?recordKey(r):'';
        if(r!==old || continuous || (['V01','V05'].includes(key) &&
          (interpolation&&cameraConfirmed || (old?.time===oldCursor)!==(r?.time===t)))) paint();
        updateTransport();
      }
      function manual(t,requested=-1) {
        stop();follow=false;setCursor(orderOnly?t:clamp(t),requested);save();
      }
      function goRecord(i) {
        if(i<0||i>=currentList.length)return;
        manual(orderOnly?i:currentList[i].time,i);
      }
      function startPlayback() {
        if(playing) {stop();updateTransport();save();return;}
        follow=false;
        const end=orderOnly?currentList.length-1:filter.to;
        if(cursor>=end) setCursor(orderOnly?0:filter.from,orderOnly?0:-1);
        playing=true;started=performance.now();offset=orderOnly?Math.max(0,ordinal):clamp(cursor);updateTransport();save();
        let lastPaint=0;
        const step=()=>{
          if(!playing)return;
          const t=Math.min(end,offset+(performance.now()-started)/1000*speed);
          if(performance.now()-lastPaint>=33 || t>=end) {
            setCursor(orderOnly?Math.floor(t):t);lastPaint=performance.now();
          }
          if(t>=end) {
            if(loop && end>(orderOnly?0:filter.from)) {
              started=performance.now();offset=orderOnly?0:filter.from;setCursor(offset);
            } else {stop();updateTransport();save();return;}
          }
          animation=requestAnimationFrame(step);
        };
        animation=requestAnimationFrame(step);
      }
      if(sampleKey) {
        cursor=orderOnly?Math.max(0,Math.min(currentList.length-1,Number.isFinite(cursor)?cursor:0)):clamp(cursor);
        selectedRecord=lookup(cursor);ordinal=orderOnly?Math.round(cursor):discrete?currentList.indexOf(selectedRecord):indexBefore(cursor);
        if(discrete){cursor=currentList[ordinal].time;selectedRecord=currentList[ordinal];}
        selected=selectedRecord?recordKey(selectedRecord):'';
        const actions=html('div','tac-transport-actions');
        prev=button('‹ Anterior registro','tac-quiet',()=>goRecord(orderOnly?ordinal-1:
          ordinal>=0&&cursor>currentList[ordinal].time?ordinal:ordinal-1));
        playButton=button('▶ Reproducir','tac-quiet',startPlayback);
        next=button('Siguiente registro ›','tac-quiet',()=>goRecord(ordinal+1));
        const restart=button('Reiniciar','tac-quiet',()=>manual(orderOnly?0:filter.from,orderOnly?0:-1));
        const label=html('label','tac-check'), followText=document.createTextNode('Seguir vídeo');
        check=html('input');check.type='checkbox';check.disabled=orderOnly||!options.verified?.();
        check.addEventListener('change',()=>{stop();follow=check.checked;if(follow)setCursor(options.currentTime?.()||0);updateTransport();save();});
        label.append(check,followText);actions.append(prev);
        if(continuous)actions.append(playButton);
        actions.append(next);
        if(continuous)actions.append(restart);
        actions.append(label);
        const loopLabel=html('label','tac-check');loopCheck=html('input');loopCheck.type='checkbox';loopCheck.checked=loop;
        loopCheck.addEventListener('change',()=>{loop=loopCheck.checked;save();});
        loopLabel.append(loopCheck,document.createTextNode('Bucle'));
        if(continuous) {
          actions.append(loopLabel);
          selectField(actions,'Velocidad',[['0.5','0,5×'],['1','1×'],['1.5','1,5×'],['2','2×']],String(speed),
            v=>{stop();speed=Number(v);updateTransport();save();});
        }
        slider=html('input','tac-slider');slider.type='range';slider.min=String(orderOnly||discrete?0:filter.from);
        slider.max=String(orderOnly||discrete?Math.max(0,currentList.length-1):filter.to);slider.step=orderOnly||discrete?'1':'any';
        slider.setAttribute('aria-label',orderOnly?'Orden del registro':'Tiempo del gráfico');
        slider.addEventListener('input',()=>discrete?goRecord(Number(slider.value)):manual(Number(slider.value)));
        const pointerTime=e=>{
          const box=slider.getBoundingClientRect(), fraction=Math.max(0,Math.min(1,(e.clientX-box.left-8)/Math.max(1,box.width-16)));
          if(discrete)goRecord(Math.round(fraction*(currentList.length-1)));
          else manual(orderOnly?Math.round(fraction*(currentList.length-1)):filter.from+fraction*(filter.to-filter.from));
        };
        slider.addEventListener('pointerdown',e=>{
          if(e.button!==0)return;
          e.preventDefault();slider.focus({preventScroll:true});slider.setPointerCapture(e.pointerId);pointerTime(e);
        });
        slider.addEventListener('pointermove',e=>{if(slider.hasPointerCapture(e.pointerId))pointerTime(e);});
        slider.addEventListener('pointerup',e=>{if(slider.hasPointerCapture(e.pointerId))slider.releasePointerCapture(e.pointerId);});
        const ticks=html('div','tac-ticks');
        const tickButton=(label,fraction,action,cls='')=>{
          const tick=button(label,'tac-tick-button '+cls,action);tick.style.left=(100*fraction)+'%';tick.title=label;
          tick.setAttribute('aria-label',label);tick.textContent='';ticks.append(tick);
        };
        currentList.forEach((r,i)=>{
          const f=orderOnly||discrete?i/Math.max(1,currentList.length-1):(r.time-filter.from)/(filter.to-filter.from||1);
          if(f>=0&&f<=1)tickButton(orderOnly?'Registro '+(i+1):'Registro · '+time(r.time),f,()=>goRecord(i));
        });
        if(continuous&&!orderOnly)for(const e of model.events.values())if(e.time_s>=filter.from && e.time_s<=filter.to)
          tickButton('Evento · '+time(e.time_s),(e.time_s-filter.from)/(filter.to-filter.from||1),()=>manual(e.time_s),'tac-event-tick');
        clock=html('span','tac-transport-clock');
        sampleStatus=html('p','tac-hint');sampleStatus.setAttribute('role','status');
        transport.append(actions,slider,ticks,clock,sampleStatus);
        updateTransport();
      }
      function renderInspector() {
        inspector.querySelector('.tac-selection')?.remove();
        if(selectedRecord) {
          const info=html('div','tac-selection');
          info.append(html('strong','','Selección'),html('p','',describe(model,key,selectedRecord)));
          const actions=html('div','tac-actions');
          const jump=button(Number.isFinite(selectedRecord.time)?'Ir al vídeo · '+time(selectedRecord.time):'Sin tiempo de vídeo','tac-quiet',()=>seek(selectedRecord.time));
          jump.dataset.focus='video-action';
          jump.disabled=!canSeek(selectedRecord.time);actions.append(jump);
          if(key==='V16' && options.evidence) {
            actions.append(button('Ver evidencia','tac-quiet',()=>showEvidence(selectedRecord.r.id)));
          }
          if(key==='V15') {
            info.append(html('p','tac-hypothesis','La relación requiere interpretación.'));
          }
          if(key==='V14') {
            const e=model.events.get(selectedRecord.r.event_id);
            if(e) info.append(html('p','tac-hint',eventName(model,e)+' · '+e.description));
          }
          if(key==='V04') info.append(html('p','tac-hint',model.d.coordinate_system?.scale==='assumed'?'Dimensiones supuestas.':'Dimensiones declaradas.'));
          if(key==='V17') info.append(html('p','tac-hint','Cobertura · '+(d.metadata?.coverage||'No comunicada.')));
          if(key==='V13') info.append(html('p','tac-hint',selectedRecord.r.groups.map(g=>g.label+' · '+g.player_ids.map(id=>playerName(model,id)).join(', ')).join(' / ')));
          if(key==='V12') info.append(html('p','tac-hint','Recuentos limitados a jugadores identificados en la región y la instantánea.'));
          const relatedEvents=[selectedRecord.r.event_id,selectedRecord.a?.id,selectedRecord.b?.id].filter(Boolean);
          const evidenceIds=[...new Set([...(selectedRecord.r.evidence_ids||[]),
            ...relatedEvents.flatMap(id=>model.events.get(id)?.evidence_ids||[]),
            ...rows(d,'evidence').filter(e=>(e.event_ids||[]).some(id=>relatedEvents.includes(id))).map(e=>e.id)])];
          if(options.evidence)for(const id of evidenceIds) {
            const link=button('Ver evidencia','tac-quiet',()=>showEvidence(id));
            link.dataset.focus='evidence-'+id;actions.append(link);
          }
          info.append(actions);inspector.prepend(info);
        }
        const existing=inspector.querySelector('.tac-records');
        if(existing) {
          for(const b of existing.querySelectorAll('.tac-record'))
            b.setAttribute('aria-pressed',String(b.dataset.focus==='record-'+(selectedRecord?recordKey(selectedRecord):'')));
          return;
        }
        const list=html('div','tac-records');
        const n=Math.ceil(currentList.length/pageSize);
        const slice=currentList.slice(page*pageSize,(page+1)*pageSize);
        const details=html('details','tac-record-list'), summary=html('summary','','Registros de la muestra ('+currentList.length+')');
        summary.dataset.focus='records-summary';details.append(summary);
        const grid=html('div','tac-record-grid');
        for(const r of slice) {
          const b=button(describe(model,key,r),'tac-record',()=>activate(r));
          b.dataset.focus='record-'+recordKey(r);
          b.setAttribute('aria-pressed',String(r===selectedRecord));grid.append(b);
        }
        details.append(grid);list.append(details);
        if(n>1) {
          const movePage=delta=>{stop();page+=delta;const i=page*pageSize;selected=recordKey(currentList[i]);
            if(sampleKey)manual(orderOnly?i:currentList[i].time,i);drawBody();save();};
          const pages=html('div','tac-pages'),prev=button('Anterior','tac-quiet',()=>movePage(-1)),
            next=button('Siguiente','tac-quiet',()=>movePage(1));
          prev.disabled=page===0;next.disabled=page===n-1;
          pages.append(prev,html('span','',String(page+1)+' / '+n),next);list.append(pages);
        }
        inspector.append(list);
      }
      shell._tacSync=t=>{
        if(!Number.isFinite(t)||!sampleKey)return;
        if(follow && options.verified?.() && !playing) {setCursor(t);save(false);}
      };
      if(sampleKey && follow && options.verified?.()) setCursor(lastTime);
      paint();
      restoreFocus();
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
      const expand=shell.querySelector('.tac-chart-head button');
      if(expand) {expand.textContent=expanded?'Cerrar ampliación':'Ampliar';expand.focus({preventScroll:true});}
    }
    shell.addEventListener('keydown',e=>{if(e.key==='Escape'&&expanded){e.preventDefault();toggleExpand();}});
    shell.clipChartExport=()=>serializeSVG(currentSVG);
    navDraw();drawBody();
    host.dispatchEvent(new CustomEvent('clip-chart-ready',{bubbles:true,detail:{getId:()=>key,getSVG:()=>shell.clipChartExport()}}));
    return {available:available.map(id=>({id,name:names[id]})), snapshots(ids) {
      const out=[];
      for(const id of ids) {
        if(!available.includes(id))throw Error('Vista no disponible');
        const seq=(id==='V03'&&(!baseModel.passSequence.every(r=>Number.isFinite(r.time))||!passNetwork(baseModel.passSequence,d)))||
          id==='V08'&&baseModel.passSequence.length;
        const records=seq?baseModel.passSequence:baseModel.data[id];
        const ts=[...new Set(records.map(r=>r.time).filter(Number.isFinite))];
        const temporal=id!=='V17' && !(id==='V03'&&!seq) && !(id==='V08'&&!seq);
        const modes=id==='V08'&&seq&&flags?.V08?['sequence','density']:[''];
        for(const mode of modes) {
          const ordered=!!seq && records.some(r=>!Number.isFinite(r.time));
          const moments=temporal&&mode!=='density'&&ordered?[...new Set([0,Math.floor((records.length-1)/2),records.length-1])]:
            temporal&&mode!=='density'&&ts.length?[...new Set([ts[0],ts[Math.floor((ts.length-1)/2)],ts[ts.length-1]])]:[null];
          for(const t of moments) {
            const target=html('div'), saved={key:id,cursor:t??0,follow:false,densityMode:mode};
            const visual=render(target,d,flags,{duration:options.duration,saved,exporting:true,model:baseModel});
            const snap=visual?.snapshot();visual?.dispose();
            if(!snap)throw Error('No se pudo representar una vista');
            out.push({id,svg:snap.svg,note:[names[id],mode==='density'?'Densidad':seq?'Secuencia':'',
              t===null?(id==='V17'?'Tipos 1–12':'Vista completa'):ordered?'Orden '+(t+1)+' de '+records.length:'Instante '+time(t),'Todos los equipos y jugadores',
              'Vistas representativas. Los tramos interpolados son aproximados. Datos completos en el documento nativo'
              ].filter(Boolean).join(' · ').slice(0,500)});
          }
        }
      }
      if(ids.includes('V17')) {
        const total=new Set(baseModel.data.V17.map(r=>r.r.type_id)).size, pages=Math.ceil(total/12);
        let p=1;
        for(;p<pages && out.length<71;p++) {
          const target=html('div'), saved={key:'V17',categoryPage:p,follow:false};
          const visual=render(target,d,flags,{duration:options.duration,saved,exporting:true,model:baseModel});
          const snap=visual?.snapshot();visual?.dispose();
          if(!snap)throw Error('No se pudo representar una vista');
          out.push({id:'V17',svg:snap.svg,note:'Eventos y cobertura · Tipos '+(p*12+1)+'–'+Math.min(total,(p+1)*12)});
        }
        if(p<pages) {
          const first=out.find(c=>c.id==='V17');
          if(first)first.note+=' · Tipos restantes en el documento nativo';
        }
      }
      if(ids.includes(key)) {
        const target=html('div');
        const visual=render(target,d,flags,{duration:options.duration,model:baseModel,exporting:true,
          saved:{key,filter:{...filter},cursor,follow:false,densityMode,selected,page,categoryPage,mode,speed,trails,originals,tracking}});
        const snap=visual?.snapshot();visual?.dispose();
        if(snap)out.push({id:key,svg:snap.svg,note:['Vista seleccionada',names[key],
          filter.team&&teamName(model,filter.team),filter.player&&playerName(model,filter.player),
          time(filter.from)+' – '+time(filter.to),
          currentList.some(r=>!Number.isFinite(r.time))?'Orden '+(ordinal+1)+' de '+currentList.length:'Cursor '+time(cursor)
          ].filter(Boolean).join(' · ').slice(0,500)});
      }
      return out;
    }, viewState(){save(false);return JSON.parse(JSON.stringify(saved));}, snapshot(){
      const svg=shell.clipChartExport();
      if(!svg) return null;
      const note=['Vista '+key,filter.team&&'Equipo '+filter.team,filter.player&&'Jugador '+filter.player,
        'Intervalo '+filter.from+'–'+filter.to+' s',selected&&'Registro '+selected,
        'Página '+(page+1),'Tipos '+(categoryPage+1)].filter(Boolean).join(' · ');
      return {id:key,svg,note:note.slice(0,500)};
    },sync(t){lastTime=t;if(shell.isConnected)shell._tacSync?.(t);},dispose(){
      stop();
      if(dialog){dialog.close();dialog.remove();dialog=null;}shell.remove();
    }};
  }
  return {...api,render,serializeSVG};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = ClipVisuals;
