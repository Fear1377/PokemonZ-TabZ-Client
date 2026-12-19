/* Export the route calculated on the compiled world graph. */
(function (root) {
  'use strict';

  const binds = {
    '1,0': ['Right','D'], '-1,0': ['Left','A'],
    '0,1': ['Up','W'], '0,-1': ['Down','S']
  };
  const validPoint = (point) => Array.isArray(point) && point.length === 2 && point.every(Number.isInteger);
  const text = (value) => String(value || '').replace(/[\x00-\x1f]/g, ' ').trim().slice(0,160);

  function keyRuns(path) {
    const runs = [];
    for (let i=1;i<path.length;i++) {
      const [x,y]=path[i], [px,py]=path[i-1];
      const pair=binds[`${x-px},${y-py}`];
      if (!pair) throw new Error('A movement step must use one adjacent tile.');
      const last=runs.at(-1);
      if(last?.arrow===pair[0]) last.tiles++;
      else runs.push({arrow:pair[0],wasd:pair[1],tiles:1});
    }
    return runs;
  }

  function make(options) {
    const {data,origin,result,destination,preferEncounters=false,keymap='arrows',clientClick=null}=options;
    if(!result?.path?.length) throw new Error('Plan a route before exporting.');
    if(!['arrows','wasd'].includes(keymap)) throw new Error('Unsupported key bindings.');
    const start=[origin.x,origin.y];
    const same=(a,b)=>a[0]===b[0]&&a[1]===b[1];
    if(!validPoint(start)||!same(result.path[0],start)) throw new Error('The route has a different start tile.');
    if(result.legs&&clientClick) throw new Error('A client click can only be calibrated for a single destination.');
    if(destination.interaction?.manualOnly&&clientClick) throw new Error('An unverified crossing must be handled in game.');
    if(clientClick&&(!validPoint(clientClick)||clientClick[0]<0||clientClick[0]>=960||clientClick[1]<0||clientClick[1]>=608))
      throw new Error('Client clicks must be inside the 960 × 608 viewport.');
    let current=start, currentZ=origin.z, tileSteps=0;
    const itinerary = result.legs
      ? result.legs.map((leg,i)=>({path:leg.path,z:leg.z??origin.z,
          target:destination.stops?.[i]||{title:leg.title},transition:leg.transition||null,
          interaction:destination.stops?.[i]?.interaction||(i===result.legs.length-1?destination.interaction:null)}))
      : [{path:result.path,z:origin.z,target:destination,transition:null,interaction:destination.interaction||null}];
    const steps=[];
    for(let i=0;i<itinerary.length;i++){
      const {path,z,target,transition,interaction}=itinerary[i];
      if(!path.length||!path.every(validPoint)||!same(path[0],current)||z!==currentZ)
        throw new Error('The exported route contains a disconnected leg or an unverified layer change.');
      const runs=keyRuns(path);
      const arrival=path.at(-1);
      steps.push({action:'walk',label:text(target.title)||'Destination',z,from:current,to:arrival,tiles:path,runs});
      tileSteps+=path.length-1;
      const next=itinerary[i+1];
      const crossing=next&&(next.z!==z||next.transition);
      if(crossing){
        if(!next.transition || next.transition.verification!=='manual')
          throw new Error('A cross-layer leg is missing a manual transition checkpoint.');
        const t=next.transition;
        if(t.source.z!==z || t.approach.x!==arrival[0] || t.approach.y!==arrival[1] || t.expectedArrival.z!==next.z)
          throw new Error('The transition checkpoint does not match the adjacent route legs.');
        steps.push({action:'transition-checkpoint',label:text(t.name)||'Area transition',
          source:{...t.source},approach:{x:arrival[0],y:arrival[1],z},
          expectedArrival:{...t.expectedArrival},verification:'manual'});
      }
      if(interaction||(!next&&clientClick)){
        const item=interaction||{label:'Calibrated destination click',tile:arrival};
        steps.push({action:clientClick?'client-click':'checkpoint',label:text(item.label),z,
          from:arrival,target:item.tile||null,prefab:item.prefab||null,
          ...(clientClick?{clientXY:clientClick,clientSize:[960,608]}:{})});
      }
      if(crossing){
        current=next.path[0];
        currentZ=next.z;
      }else{
        current=arrival;
        currentZ=z;
      }
    }
    return {schema:'tabz-tile-route-v2',worldSha256:data.mapSha256,mode:preferEncounters?'prefer-fewer-encounters':'shortest',
      start:{x:start[0],y:start[1],z:origin.z},end:{x:current[0],y:current[1],z:currentZ},
      keymap,tileSteps,warpCount:result.warps||0,transitionPolicy:'manual-confirmation-required',
      timing:{tapMs:130,gapMs:75},steps};
  }

  function ahk(plan) {
    const quote=(value)=>'"'+text(value).replace(/`/g,'``').replace(/"/g,'""')+'"';
    const body=[];
    for(const command of plan.steps){
      if(command.action==='walk'){
        for (const run of command.runs) {
          const key=plan.keymap==='wasd'?run.wasd:run.arrow;
          body.push(`        if !Walk(hwnd, "${key}", ${run.tiles})`, '            return');
        }
      }else if(command.action==='transition-checkpoint'){
        const s=command.source, a=command.approach, e=command.expectedArrival;
        const instructions=`AREA TRANSITION: ${command.label}. Walk to/activate the entrance at ${s.x}, ${s.y} on layer ${s.z}. After the game changes area, verify that you are on layer ${e.z} at the inferred landing tile ${e.x}, ${e.y}. This landing is an estimate from map data, not live detection. Cancel if the area or position differs; do not continue on an unconfirmed position. Press OK only after checking.`;
        body.push(`        if MsgBox(${quote(instructions)}, "TabZ area transition checkpoint", "OKCancel Icon!") != "OK"`,
          '            return','        if !Running || !WinActive("ahk_id " hwnd)','            return');
      }else{
        const tile=command.target?` at world tile ${command.target.join(', ')}`:'';
        const at=`${command.from.join(', ')} on layer ${command.z??plan.start.z}`;
        const instructions=command.action==='client-click'
          ? `Verify your character is at ${at} and the camera is aligned for the calibrated click. Press OK to click.`
          : `${command.label}${tile}. Confirm your character is at ${at}, perform the interaction in game, then press OK to continue.`;
        body.push(`        if MsgBox(${quote(instructions)}, "TabZ route checkpoint", "OKCancel Icon!") != "OK"`,
          '            return','        if !Running || !WinActive("ahk_id " hwnd)','            return');
        if(command.action==='client-click'){
          body.push('        WinGetClientPos(,, &width, &height, "ahk_id " hwnd)',
            '        if width != 960 || height != 608','            return',
            `        ControlClick("x${command.clientXY[0]} y${command.clientXY[1]}", "ahk_id " hwnd, , "Left", 1, "NA Pos")`);
        }
      }
    }
    const tile=[plan.start.x,plan.start.y,plan.start.z].join(', ');
    return [
      '#Requires AutoHotkey v2.0', '#SingleInstance Ignore',
      '; Source-derived movement. Cross-area transitions pause for manual confirmation.',
      '; End the run with F9 or switch away from the game.',
      'global Running := false', 'SetKeyDelay(-1, -1)', '',
      '#HotIf GameWindow()', 'F8::RunRoute()', 'F9::StopRoute()', '#HotIf', '',
      'GameWindow() {',
      '    hwnd := WinActive("ahk_exe dreamseeker.exe")',
      '    if !hwnd || WinGetTitle("ahk_id " hwnd) != "Pokemon Z"',
      '        return 0',
      '    WinGetClientPos(,, &width, &height, "ahk_id " hwnd)',
      '    return width = 960 && height = 608 ? hwnd : 0', '}', '',
      'StopRoute() {', '    global Running', '    Running := false', '}', '',
      'Walk(hwnd, key, count) {', '    global Running',
      '    target := "ahk_id " hwnd', '    Loop count {',
      '        if !Running || GameWindow() != hwnd', '            return false',
      '        ControlSend("{" key " down}", , target)', '        try {',
      `            Sleep(${plan.timing.tapMs})`, '        } finally {',
      '            try ControlSend("{" key " up}", , target)', '        }',
      `        Sleep(${plan.timing.gapMs})`, '    }', '    return true', '}', '',
      'RunRoute() {', '    global Running', '    hwnd := GameWindow()',
      '    if Running || !hwnd', '        return',
      `    if MsgBox(${quote(`Confirm your current BYOND map tile is ${tile} and the character is standing on the field.`)}, "TabZ route start", "OKCancel Icon!") != "OK"`,
      '        return', '    if GameWindow() != hwnd', '        return',
      '    Running := true', '    try {', ...body,
      '    } finally {', '        Running := false', '    }', '}', ''
    ].join('\r\n');
  }

  const api={keyRuns,make,ahk};
  if(typeof module!=='undefined'&&module.exports) module.exports=api;
  root.TabZMacro=api;
})(globalThis);
