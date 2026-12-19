POKEMON Z TABS - EMERGENCY STOP CONTROL

This package adds an independent Windows stop command to the existing Safe Combat Fix build.

HOW TO USE
1. Extract this ZIP into a NEW folder. Do not overwrite your working folder.
2. If training becomes uncontrollable, open the extracted folder, then open:
   PokemonZ-Tabs-2.6.1\bot\level-run\EMERGENCY STOP TRAINING.cmd
3. The command creates the existing stop-autolevel, stop-battle-loop, and stop-level-tab signal files.
4. It does not close the game or delete training data.

IMPORTANT LIMITATION
This is an independent emergency STOP, not a live PAUSE/RESUME dashboard repair. The supplied package has an AutoLevel supervisor that runs a training round as a child process; the stop signals ask that round to end and prevent the supervisor from starting another round. The command window reports that a stop was requested, not that the process has already exited.

TEST STATUS
The command file contents and archive integrity can be checked here, but this environment cannot run the user's Windows game session. Please test while in a safe area before relying on it.
