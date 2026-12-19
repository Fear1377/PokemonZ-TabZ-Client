'use strict';

const data = globalThis.TABZ_WORLD;
const routing = TabZRouting.create(data);
const $ = (id) => document.getElementById(id);
const { width, height } = data, canvas = $('map');
const ctx = canvas.getContext('2d');
const terrainImages = new Map();
const palette = [[12, 21, 22], [47, 76, 69], [29, 41, 43], [185, 125, 68], [70, 106, 75], [161, 65, 77]];
const terrainNames = ['Void', 'Walkable', 'Wall, water, or occupied', 'Transition or hazard', 'Encounter spawn', 'Boss tile'];
const glyphs = {'Quest giver':'#f2ce82', NPC:'#b0c9d1', Resource:'#a3e392', 'Encounter area':'#7db789', Boss:'#f08093', Transition:'#d7a770', Hazard:'#f9a66e'};
const categoryOrder = ['Quest giver','Resource','Boss','Transition','Hazard','NPC','Encounter area'];
const messages = {
  'different-layer':'These points are on different layers. Use a confirmed in-game transition and set a new start.',
  'blocked-start':'Choose a walkable start tile.',
  'no-approach':'The source map shows no walkable approach to this destination.',
  disconnected:'No continuous walking route is available on this layer. Look for a verified in-game connection.'
};
let selection = null, destination = null, drawnRoute = null, exportRoute = null;

canvas.width = width;
canvas.height = height;
$('coverage').textContent = `${data.layers.length} layers · ${data.counts['Quest giver']} quest-giver placements`;
$('start-x').max = width;
$('start-y').max = height;
$('goal-x').max = width;
$('goal-y').max = height;
for (const layer of data.layers) {
  for (const id of ['map-z', 'start-z', 'goal-z', 'filter-z']) $(id).add(new Option(`Layer ${layer.z}`, layer.z));
}
for (const kind of categoryOrder) $('kind').add(new Option(kind, kind));
for (const [i, quest] of data.quests.entries()) $('quests').add(new Option(quest.name, i));
for (const [text, color] of Object.entries({'Walkable':'#2f4c45','Wall or water':'#334246','Giver':'#f2ce82','Plant or resource':'#a3e392','Transition or hazard':'#d7a770','Boss':'#f08093','Start and route':'#d2ffab'})) {
  const item = document.createElement('span');
  const swatch = document.createElement('i');
  swatch.className = 'swatch';
  swatch.style.setProperty('--swatch', color);
  item.append(swatch, text);
  $('legend').append(item);
}

const viewZ = () => Number($('map-z').value);
const start = () => ({z:Number($('start-z').value), x:$('start-x').valueAsNumber, y:$('start-y').valueAsNumber});

function draw() {
  const z = viewZ();
  let terrain = terrainImages.get(z);
  if (!terrain) {
    terrain = ctx.createImageData(width, height);
    const cells = routing.cells(z);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const color = palette[cells[(height - y - 1) * width + x]];
        const i = (y * width + x) * 4;
        terrain.data.set([...color, 255], i);
      }
    }
    terrainImages.set(z, terrain);
  }
  ctx.putImageData(terrain, 0, 0);
  for (const point of data.points) {
    if (point.z !== z || point.kind === 'Encounter area') continue;
    ctx.fillStyle = glyphs[point.kind];
    ctx.fillRect(point.x - 2, height - point.y - 1, 3, 3);
  }
  if (destination?.z === z) {
    ctx.strokeStyle = '#ffe3a5';
    for (const [x, y] of destination.tiles) ctx.strokeRect(x - 3, height - y - 2, 5, 5);
  }
  if (drawnRoute?.z === z) {
    ctx.beginPath();
    for (const [i, [x, y]] of drawnRoute.path.entries()) {
      if (i) ctx.lineTo(x - 0.5, height - y + 0.5);
      else ctx.moveTo(x - 0.5, height - y + 0.5);
    }
    ctx.strokeStyle = '#d2ffab';
    ctx.lineWidth = 2;
    ctx.stroke();
  }
  const origin = start();
  if (origin.z === z && Number.isFinite(origin.x) && Number.isFinite(origin.y)) {
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 1;
    ctx.strokeRect(origin.x - 3, height - origin.y - 2, 5, 5);
  }
}

function clearRoute() {
  drawnRoute = null;
  exportRoute = null;
  $('macro-export').hidden = true;
  $('route-summary').textContent = '';
  $('directions').replaceChildren();
  $('directions').hidden = true;
}

function setDestination(target) {
  destination = target;
  clearRoute();
  if (target) $('map-z').value = target.z;
  $('destination').textContent = target?.summary || 'Choose a quest step or map location.';
  draw();
}

function clearSelection() {
  selection = null;
  $('quests').value = '';
  $('phase').disabled = true;
  $('quest-info').hidden = true;
  $('site-field').hidden = true;
  for (const item of $('locations').querySelectorAll('button')) item.setAttribute('aria-pressed', 'false');
}

function tileDestination(x,y,z) {
  if (!Number.isInteger(x) || !Number.isInteger(y) || x<1 || x>width || y<1 || y>height || !routing.cells(z)) {
    setDestination(null);
    $('route-summary').textContent = 'Enter a valid destination tile.';
    return;
  }
  clearSelection();
  $('goal-x').value=x;
  $('goal-y').value=y;
  $('goal-z').value=z;
  setDestination({z,tiles:[[x,y]],reach:0,title:`Tile ${x}, ${y}`,summary:`Exact destination · ${x}, ${y} · layer ${z}`});
}

function list() {
  const term = $('search').value.toLocaleLowerCase().trim();
  const category = $('kind').value, layer = $('filter-z').value;
  const matching = data.points.filter((p) => (!category || p.kind === category) && (!layer || p.z === Number(layer))
    && (!term || `${p.name} ${p.area} ${p.path}`.toLocaleLowerCase().includes(term)))
    .sort((a,b) => categoryOrder.indexOf(a.kind)-categoryOrder.indexOf(b.kind) || a.z-b.z || a.name.localeCompare(b.name));
  const shown = matching.slice(0, 100);
  $('matches').textContent = matching.length > shown.length ? `Showing ${shown.length} of ${matching.length}. Narrow the search for more.` : `${matching.length} locations`;
  $('locations').replaceChildren();
  for (const p of shown) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'item';
    button.setAttribute('aria-pressed', String(p === selection));
    const detail = document.createElement('small');
    detail.textContent = `${p.area} · layer ${p.z} · ${p.x}, ${p.y}`;
    button.append(p.name, detail);
    button.addEventListener('click', () => {
      clearSelection();
      selection = p;
      const transition = p.kind === 'Transition' || p.kind === 'Hazard';
      const mappedTarget = ['Quest giver','NPC','Resource','Boss'].includes(p.kind);
      setDestination({z:p.z, tiles:[[p.x,p.y]], reach:1, title:p.name,
        ...(mappedTarget ? {interaction:{label:`Interact with ${p.name}`,tile:[p.x,p.y],prefab:p.path}} : {}),
        ...(transition ? {interaction:{label:`Verify the crossing at ${p.name} in game`,tile:[p.x,p.y],prefab:p.path,manualOnly:true}} : {}),
        summary:`${p.name} · ${p.area} · ${p.kind}${transition ? ' · destination or trigger rules unverified' : ''}`});
      for (const item of $('locations').querySelectorAll('button')) item.setAttribute('aria-pressed', String(item === button));
    });
    $('locations').append(button);
  }
}

function selectQuest(event) {
  const chosen = $('quests').value;
  $('phase').disabled = chosen === '';
  $('quest-info').hidden = chosen === '';
  const phase = $('phase').value;
  $('site-field').hidden = chosen === '' || !['objective','itinerary'].includes(phase);
  selection = null;
  for (const item of $('locations').querySelectorAll('button')) item.setAttribute('aria-pressed', 'false');
  if (chosen === '') return setDestination(null);
  const quest = data.quests[Number(chosen)];
  if (event.target.id === 'quests') {
    $('site').replaceChildren(new Option('Nearest reachable site', ''));
    for (const [i, [x,y]] of quest.targets.entries()) $('site').add(new Option(`Site ${i+1} · ${x}, ${y}`, i));
  }
  const site = $('site').value;
  const targets = site === '' ? quest.targets : [quest.targets[Number(site)]];
  const objective = {z:quest.z, tiles:targets, reach:quest.reach, title:'Objective approach',interaction:{label:quest.objective}};
  const giver = {z:quest.z, tiles:[quest.giverTile], reach:1, title:'Quest giver',
    interaction:{label:`Talk to ${quest.giver}`,tile:quest.giverTile,prefab:quest.giverPrefab}};
  $('quest-info').textContent = `${quest.giver} · ${quest.objective}`;
  if (phase === 'objective') {
    return setDestination({...objective,
      summary:`${quest.name} · ${quest.objective}. The route ends at an approach to one objective site.`});
  }
  if (phase === 'itinerary') {
    return setDestination({z:quest.z, tiles:[...giver.tiles,...objective.tiles],
      stops:[giver,objective,{...giver,title:'Turn-in',interaction:{...giver.interaction,label:`Turn in ${quest.name} to ${quest.giver}`}}],
      summary:`${quest.name} · ${quest.objective}. The itinerary includes one objective approach and the return leg.`});
  }
  const title = phase === 'return' ? 'Return to' : 'Talk to';
  setDestination({...giver,interaction:{...giver.interaction,label:`${title} ${quest.giver}`},
    summary:`${quest.name} · ${title} ${quest.giver}`});
}

function directions(path, title = '') {
  const runs = [];
  for (let i = 1; i < path.length; i++) {
    const [x, y] = path[i], [px, py] = path[i - 1];
    const key = x === px ? (y > py ? 'Up' : 'Down') : (x > px ? 'Right' : 'Left');
    const last = runs.at(-1);
    if (last?.key === key) last.count++;
    else runs.push({ key, count:1 });
  }
  const output = $('directions');
  if (title) {
    const heading = document.createElement('li');
    heading.textContent = title;
    heading.style.fontWeight = 'bold';
    output.append(heading);
  }
  for (const run of runs) {
    const item = document.createElement('li');
    item.textContent = `${run.key} × ${run.count}`;
    output.append(item);
  }
  output.hidden = !output.childElementCount;
}

$('plan').addEventListener('click', () => {
  clearRoute();
  if (!destination) { $('route-summary').textContent = 'Choose a quest step or map location first.'; return; }
  const origin = start();
  let result = destination.stops ? routing.itinerary(origin, destination.stops, $('quiet').checked)
    : routing.route(origin, destination, $('quiet').checked);
  if (!result.path && !destination.stops && ['different-layer', 'disconnected'].includes(result.reason)) {
    const across = routing.crossRoute(origin, destination, $('quiet').checked);
    if (across.path) result = across;
  }
  if (!result.path) {
    $('route-summary').textContent = (result.stop ? `${result.stop}. ` : '') + messages[result.reason];
  } else {
    drawnRoute = {z:origin.z, path:result.path};
    exportRoute = {origin,result,destination,preferEncounters:$('quiet').checked};
    $('macro-export').hidden = false;
    const end = result.path.at(-1);
    $('map-z').value = origin.z;
    $('route-summary').textContent = result.warps
      ? `${result.legs.reduce((n, leg) => n + leg.path.length - 1, 0)} walking steps through ${result.warps} warp(s). Exported routes pause at every transition for manual area and landing-position confirmation.`
      : `${result.path.length - 1} steps · stop at ${end[0]}, ${end[1]}`;
    if (result.legs) for (const leg of result.legs) directions(leg.path, leg.title);
    else directions(result.path);
  }
  draw();
});

function downloadMacro(ext) {
  if (!exportRoute) return;
  try {
    const clientClick=$('click-end').checked?[$('click-x').valueAsNumber,$('click-y').valueAsNumber]:null;
    const plan=TabZMacro.make({data,...exportRoute,keymap:$('bindings').value,clientClick});
    const contents=ext==='json'?JSON.stringify(plan,null,2)+'\n':'\ufeff'+TabZMacro.ahk(plan);
    const url=URL.createObjectURL(new Blob([contents],{type:ext==='json'?'application/json':'text/plain'}));
    const anchor=document.createElement('a');
    anchor.href=url;
    anchor.download=`TabZ-z${plan.start.z}-${plan.start.x}-${plan.start.y}-to-${plan.end.x}-${plan.end.y}.${ext}`;
    anchor.click();
    setTimeout(()=>URL.revokeObjectURL(url),3000);
  } catch(error) { $('route-summary').textContent=error.message; }
}
$('download-json').addEventListener('click',()=>downloadMacro('json'));
$('download-ahk').addEventListener('click',()=>downloadMacro('ahk'));
$('set-goal').addEventListener('click',()=>tileDestination($('goal-x').valueAsNumber,$('goal-y').valueAsNumber,Number($('goal-z').value)));

function tileAt(event) {
  const bounds = canvas.getBoundingClientRect();
  const scale = Math.min(bounds.width / width, bounds.height / height);
  const col = Math.floor((event.clientX - bounds.left - (bounds.width - width * scale) / 2) / scale);
  const row = Math.floor((event.clientY - bounds.top - (bounds.height - height * scale) / 2) / scale);
  return col >= 0 && col < width && row >= 0 && row < height ? [col + 1, height - row] : null;
}

canvas.addEventListener('mousemove', (e) => {
  const point = tileAt(e);
  if (!point) return;
  const [x, y] = point, z = viewZ();
  $('tile-info').textContent = `Layer ${z} · ${x}, ${y} · ${terrainNames[routing.cells(z)[routing.index(x, y)]]}`;
});
canvas.addEventListener('click', (e) => {
  const point = tileAt(e);
  if (!point) return;
  if ($('map-click').value==='goal') return tileDestination(...point,viewZ());
  $('start-x').value = point[0];
  $('start-y').value = point[1];
  $('start-z').value = viewZ();
  clearRoute();
  draw();
});
for (const id of ['quests','phase','site']) $(id).addEventListener('change', selectQuest);
for (const id of ['kind','filter-z']) $(id).addEventListener('change', list);
$('search').addEventListener('input', list);
$('map-z').addEventListener('change', draw);
for (const id of ['start-x','start-y','start-z','quiet']) $(id).addEventListener('input', () => { clearRoute(); draw(); });
list();
draw();
