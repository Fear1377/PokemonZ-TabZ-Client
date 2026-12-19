/* Cardinal routes over the source map. Transition destinations require server rules. */
(function (root) {
  'use strict';

  class MinHeap {
    constructor() { this.nodes = []; }
    push(index, priority) {
      const nodes = this.nodes;
      let spot = nodes.length;
      while (spot > 0) {
        const parent = (spot - 1) >> 1;
        if (nodes[parent].priority <= priority) break;
        nodes[spot] = nodes[parent];
        spot = parent;
      }
      nodes[spot] = { index, priority };
    }
    pop() {
      const nodes = this.nodes;
      const first = nodes[0], last = nodes.pop();
      if (!nodes.length) return first;
      let spot = 0;
      while (spot * 2 + 1 < nodes.length) {
        let child = spot * 2 + 1;
        if (child + 1 < nodes.length && nodes[child + 1].priority < nodes[child].priority) child++;
        if (last.priority <= nodes[child].priority) break;
        nodes[spot] = nodes[child];
        spot = child;
      }
      nodes[spot] = last;
      return first;
    }
  }

  function create(data) {
    const { width, height } = data;
    const size = width * height;
    const layers = new Map(), penalties = new Map();
    const inside = (x, y) => Number.isInteger(x) && Number.isInteger(y) && x > 0 && x <= width && y > 0 && y <= height;
    const index = (x, y) => (y - 1) * width + x - 1;
    const point = (i) => [i % width + 1, Math.floor(i / width) + 1];
    const walkable = (cell) => cell === 1 || cell === 4;

    function cells(z) {
      if (!layers.has(z)) {
        const layer = data.layers.find((entry) => entry.z === z);
        if (!layer) return null;
        layers.set(z, Uint8Array.from(atob(layer.cells), (char) => char.charCodeAt(0)));
      }
      return layers.get(z);
    }

    function risk(z) {
      if (penalties.has(z)) return penalties.get(z);
      const map = new Uint8Array(size);
      for (const p of data.points) {
        if (p.z !== z || !['Boss', 'Encounter area'].includes(p.kind)) continue;
        const radius = p.kind === 'Boss' ? 4 : 2;
        const weight = p.kind === 'Boss' ? 8 : 2;
        for (let dy = -radius; dy <= radius; dy++) {
          for (let dx = -radius; dx <= radius; dx++) {
            const dist = Math.abs(dx) + Math.abs(dy);
            if (dist > radius || !inside(p.x + dx, p.y + dy)) continue;
            const i = index(p.x + dx, p.y + dy);
            map[i] = Math.max(map[i], weight * (radius + 1 - dist));
          }
        }
      }
      penalties.set(z, map);
      return map;
    }

    function approaches(target, layer) {
      const goals = new Set();
      for (const [gx, gy] of target.tiles) {
        const reach = target.reach;
        for (let dy = -reach; dy <= reach; dy++) {
          for (let dx = -reach; dx <= reach; dx++) {
            if (Math.abs(dx) + Math.abs(dy) > reach || !inside(gx + dx, gy + dy)) continue;
            const i = index(gx + dx, gy + dy);
            if (walkable(layer[i])) goals.add(i);
          }
        }
      }
      return goals;
    }

    function route(start, target, quiet = false) {
      if (start.z !== target.z) return { reason: 'different-layer' };
      const layer = cells(start.z);
      if (!layer || !inside(start.x, start.y) || !walkable(layer[index(start.x, start.y)])) {
        return { reason: 'blocked-start' };
      }
      const goals = approaches(target,layer);
      if (!goals.size) return { reason: 'no-approach' };
      const destinations = [...goals].map(point);
      const estimate = (x, y) => {
        let near = Infinity;
        for (const [gx, gy] of destinations) near = Math.min(near, Math.abs(gx - x) + Math.abs(gy - y));
        return near;
      };
      const rates = quiet ? risk(start.z) : null;
      const previous = new Int32Array(size).fill(-1);
      const costs = new Uint32Array(size).fill(0xffffffff);
      const visited = new Uint8Array(size);
      const queue = new MinHeap(), origin = index(start.x, start.y);
      costs[origin] = 0;
      queue.push(origin, estimate(start.x, start.y));
      while (queue.nodes.length) {
        const { index: i } = queue.pop();
        if (visited[i]) continue;
        if (goals.has(i)) {
          const path = [];
          for (let cursor = i; cursor >= 0; cursor = previous[cursor]) path.push(point(cursor));
          return { path: path.reverse(), cost: costs[i] };
        }
        visited[i] = 1;
        const [x, y] = point(i);
        for (const [nx, ny] of [[x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]]) {
          if (!inside(nx, ny)) continue;
          const next = index(nx, ny);
          if (visited[next] || !walkable(layer[next])) continue;
          const total = costs[i] + 1 + (rates ? rates[next] : 0);
          if (total >= costs[next]) continue;
          costs[next] = total;
          previous[next] = i;
          queue.push(next, total + estimate(nx, ny));
        }
      }
      return { reason: 'disconnected' };
    }

    function itinerary(start, stops, quiet = false) {
      const layer=cells(start.z);
      if(!layer||!inside(start.x,start.y)||!walkable(layer[index(start.x,start.y)])) return {reason:'blocked-start'};
      const mismatch=stops.find(stop=>stop.z!==start.z);
      if(mismatch) return {reason:'different-layer',stop:mismatch.title};
      const goals=stops.map(stop=>approaches(stop,layer));
      const missing=goals.findIndex(set=>!set.size);
      if(missing>=0) return {reason:'no-approach',stop:stops[missing].title};
      // Search over tile and next required stop together, so an early arrival
      // cannot lock the itinerary into a longer route to a later checkpoint.
      const capacity=(stops.length+1)*size;
      const previous=new Int32Array(capacity).fill(-1);
      const costs=new Uint32Array(capacity).fill(0xffffffff);
      const done=new Uint8Array(capacity);
      const queue=new MinHeap();
      const origin=index(start.x,start.y), rates=quiet?risk(start.z):null;
      costs[origin]=0;
      queue.push(origin,0);
      let furthest=0;
      while(queue.nodes.length){
        const {index:node}=queue.pop();
        if(done[node]) continue;
        done[node]=1;
        const phase=Math.floor(node/size), tile=node%size;
        furthest=Math.max(furthest,phase);
        if(phase===stops.length){
          const chain=[];
          for(let n=node;n>=0;n=previous[n]) chain.push(n);
          chain.reverse();
          const path=[point(origin)], legs=[];
          let current=[point(origin)], active=0;
          for(const n of chain.slice(1)){
            const nextPhase=Math.floor(n/size), at=point(n%size);
            if(nextPhase!==active){
              legs.push({title:stops[active].title,path:current});
              current=[at];
              active=nextPhase;
            } else {
              path.push(at);
              current.push(at);
            }
          }
          return {path,legs,cost:costs[node]};
        }
        if(goals[phase].has(tile)){
          const advance=node+size;
          if(costs[node]<costs[advance]){
            costs[advance]=costs[node];
            previous[advance]=node;
            queue.push(advance,costs[advance]);
          }
        }
        const [x,y]=point(tile);
        for(const [nx,ny] of [[x-1,y],[x+1,y],[x,y-1],[x,y+1]]){
          if(!inside(nx,ny)) continue;
          const destination=index(nx,ny), next=phase*size+destination;
          if(done[next]||!walkable(layer[destination])) continue;
          const candidate=costs[node]+1+(rates?rates[destination]:0);
          if(candidate>=costs[next]) continue;
          costs[next]=candidate;
          previous[next]=node;
          queue.push(next,candidate);
        }
      }
      return {reason:'disconnected',stop:stops[furthest]?.title};
    }

    /* Routes that cross layers or walled-off areas through paired warps (World.dmm names them in
       pairs such as ToMansion / LeaveMansion). The server decides the exact landing tile, so the
       route lands on the first walkable tile beside the paired warp and says so. */
    function warpLinks() {
      const links = new Map();
      for (const w of (data.warps || [])) {
        if (!w.to) continue;
        const land = cells(w.to.z);
        if (!land) continue;
        let landing = null;
        for (const [dx, dy] of [[0, -1], [0, 1], [-1, 0], [1, 0], [0, 0]]) {
          const x = w.to.x + dx, y = w.to.y + dy;
          if (inside(x, y) && walkable(land[index(x, y)])) { landing = { z: w.to.z, i: index(x, y) }; break; }
        }
        if (!landing) continue;
        const from = cells(w.z);
        for (const [dx, dy] of [[0, -1], [0, 1], [-1, 0], [1, 0]]) {
          const x = w.x + dx, y = w.y + dy;
          if (!inside(x, y) || !walkable(from[index(x, y)])) continue;
          const key = w.z * size + index(x, y);
          if (!links.has(key)) links.set(key, []);
          links.get(key).push({ to: landing.z * size + landing.i, name: w.name, at: [w.x, w.y, w.z] });
        }
      }
      return links;
    }

    function crossRoute(start, target, quiet = false) {
      const startLayer = cells(start.z), endLayer = cells(target.z);
      if (!startLayer || !endLayer || !inside(start.x, start.y) || !walkable(startLayer[index(start.x, start.y)])) {
        return { reason: 'blocked-start' };
      }
      const goals = new Set([...approaches(target, endLayer)].map((i) => target.z * size + i));
      if (!goals.size) return { reason: 'no-approach' };
      const links = warpLinks();
      const previous = new Map(), costs = new Map(), how = new Map();
      const queue = new MinHeap(), origin = start.z * size + index(start.x, start.y);
      costs.set(origin, 0);
      queue.push(origin, 0);
      const done = new Set();
      while (queue.nodes.length) {
        const { index: node } = queue.pop();
        if (done.has(node)) continue;
        done.add(node);
        if (goals.has(node)) {
          const chain = [];
          for (let n = node; n !== undefined; n = previous.get(n)) chain.push(n);
          chain.reverse();
          const legs = [];
          let current = { z: start.z, title: `Layer ${start.z}`, path: [point(chain[0] % size)] };
          for (const n of chain.slice(1)) {
            const z = Math.floor(n / size), at = point(n % size), via = how.get(n);
            if (via) {
              legs.push(current);
              const previousNode = previous.get(n);
              const approach = point(previousNode % size);
              current = {
                z,
                title: `Layer ${z} after ${via.name}`,
                path: [at],
                transition: {
                  name: via.name,
                  source: { z: Math.floor(previousNode / size), x: via.at[0], y: via.at[1] },
                  approach: { z: Math.floor(previousNode / size), x: approach[0], y: approach[1] },
                  expectedArrival: { z, x: at[0], y: at[1] },
                  verification: 'manual'
                }
              };
            } else {
              current.path.push(at);
            }
          }
          legs.push(current);
          return { path: legs[0].path, legs, cost: costs.get(node), warps: legs.length - 1 };
        }
        const z = Math.floor(node / size), tile = node % size, layer = cells(z);
        const rates = quiet ? risk(z) : null;
        const [x, y] = point(tile);
        const steps = [];
        for (const [nx, ny] of [[x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]]) {
          if (inside(nx, ny) && walkable(layer[index(nx, ny)])) steps.push([z * size + index(nx, ny), 1 + (rates ? rates[index(nx, ny)] : 0), null]);
        }
        for (const link of links.get(node) || []) steps.push([link.to, 2, link]);
        for (const [next, step, link] of steps) {
          if (done.has(next)) continue;
          const total = costs.get(node) + step;
          if (total >= (costs.get(next) ?? Infinity)) continue;
          costs.set(next, total);
          previous.set(next, node);
          if (link) how.set(next, link); else how.delete(next);
          queue.push(next, total);
        }
      }
      return { reason: 'disconnected' };
    }

    return { cells, route, itinerary, crossRoute, point, index, walkable };
  }

  const api = { create };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TabZRouting = api;
})(globalThis);
