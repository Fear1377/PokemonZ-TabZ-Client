
// ==================================================
// BASIC DATA TYPES
// ==================================================

Pools
	var
		max = 100
		cur = 100

	proc
		Add(amount)
			cur = min(max, cur + amount)
			return cur

		Sub(amount)
			cur = max(0, cur - amount)
			return cur


Stats
	var
		Bonus = ""


// ==================================================
// TEAM
// ==================================================

team
	var
		list/players = list()


// ==================================================
// BATTLE CONTROLLER
// ==================================================

TurnControl
	var
		Weather = "None"
		WeatherCount = 0
		Terrain = "None"
		TerrainCount = 0

		swapmap/map

		list
			TeamA = list()
			TeamB = list()
			TeamC = list()


// ==================================================
// SWAPMAP
// ==================================================

swapmap
	var
		z1 = 1

	proc
		AllTurfs(z)
			return list()


// ==================================================
// MOB VARIABLES
// ==================================================

mob
	var
		Species = "MissingNo"
		Type1 = "Normal"
		Type2 = null
		Weight = 0
		isDead = 0

		Abilities/Ability

		Pools
			HP
			PP
			MP

		Stats
			Effect

		tmp
			TurnControl/mahTurn
			team/team
			techs/Charging

			list
				TrapList = list()
				attackarea = list()


// ==================================================
// POKEMON
// ==================================================

Pokemon
	parent_type = /mob

	proc
		Damage(Pokemon/M, power, techs/E, recoil=0)
			if(M && M.HP)
				M.HP.Sub(power)
			return

		PureDamage(Pokemon/M, power)
			if(M && M.HP)
				M.HP.Sub(power)
			return

		StatusEffect(Pokemon/M, Effect="None", Percent=100, Timer=0)
			return

		SameTeam(Pokemon/M)
			return 0

		AbiCheck(FakeAbi)
			return 0

		AbiProbCheck(probnum=0, mob/M)
			return prob(probnum)

		PushBack(mob/M, push=1)
			return

		BattleTP(mob/T, style="Behind")
			return

		AOE(distance=0, middle=0)
			return

		Heal(amount)
			if(HP)
				HP.Add(amount)
			return
	Fake
		var/tmp/Pokemon/Owner = null
		DoubleTeam
			density = 0


// ==================================================
// GLOBAL PROCS
// ==================================================

proc
	MultiHit(Pokemon/U)
		return rand(2, 5)

	GetAOE(atom/A, distance=0, middle=0, Shape="Normal", subtract=0, LoS=FALSE)
		return list()

	GetSecretPowerEffect(Pokemon/P)
		return "Sleep"

	GetMoveEnvironment(Pokemon/P)
		return list()

	Battlers(Pokemon/M)
		if(M && M.mahTurn)
			return M.mahTurn.TeamA + M.mahTurn.TeamB + M.mahTurn.TeamC
		return list()
	reverseList(list/lister)
		var/lenght = lister.len
		var/list/newList = list()
		for(var/i=lenght,i>=1,i--)
			newList += lister[i]
		return newList
	GetArea(atom/A,distance,middle=0,Shape="Normal",subtract=0,LoS = FALSE,atom/Ref)
		var/list/L = list()
		if(A)
			if(!Ref)
				Ref = usr
			switch(Shape)
				if("Line")
					if(middle)
						var/turf/T = locate(A)
						L += T
					for(var/dr in list(NORTH,SOUTH,EAST,WEST))
						var/turf/T = get_step(A,dr)
						if(T && !istype(T,/turf/Void/))
							if(!(subtract>0))L += T
							for(var/o=1, o<=distance-1, o++)
								T = get_step(T,dr)
								if(T && !istype(T,/turf/Void/))
									if(o+1>subtract)
										L += T
								else break
				if("Self Square")
					var/X = 0
					X = max(round((distance-1)/2),0)
					for(var/turf/t in view(A,X))
						if(!istype(t,/turf/Void))
							L += t
				if("Square")
					var/Y = distance
					var/X = 0
					X = max(round((Y-1)/2),1)
					var/turf/t1 = get_step(Ref,get_dir(Ref,A))
					if(t1)
						if(t1!=A.loc && !istype(t1,/turf/Void/))L += t1
						for(var/iy=1,iy<=Y,iy++)
							var/turf/tx1 = t1
							for(var/ix=1,ix<=X,ix++)
								tx1 = get_step(tx1,turn(get_dir(Ref,A),90))
								if(tx1)		if(tx1!=A.loc && !istype(tx1,/turf/Void/))L += tx1
								else break
							var/turf/tx2 = t1
							for(var/ix=1,ix<=X,ix++)
								tx2 = get_step(tx2,turn(get_dir(Ref,A),-90))
								if(tx2)		if(tx2!=A.loc && !istype(tx2,/turf/Void/))L += tx2
								else break
							t1 = get_step(t1,get_dir(Ref,A))
							if(t1&&iy!=Y) if(t1!=A.loc && !istype(t1,/turf/Void/))L += t1
							else break


					/*var/range = round(distance/2)
					switch(A.dir)
						if(NORTH)
							for(var/turf/T in block(locate(A.x-range,A.y+1,A.z),locate(A.x+range,A.y+distance,A.z)))
								if(T!=A.loc && !istype(T,/turf/Void/))L += T
						if(SOUTH)
							for(var/turf/T in block(locate(A.x-range,A.y-distance,A.z),locate(A.x+range,A.y-1,A.z)))
								if(T!=A.loc && !istype(T,/turf/Void/))L += T
						if(EAST)
							for(var/turf/T in block(locate(A.x+1,A.y-range,A.z),locate(A.x+distance,A.y+range,A.z)))
								if(T!=A.loc && !istype(T,/turf/Void/))L += T
						if(WEST)
							for(var/turf/T in block(locate(A.x-distance,A.y-range,A.z),locate(A.x-1,A.y+range,A.z)))
								if(T!=A.loc && !istype(T,/turf/Void/))L += T*/
				else
					if(!middle)
						for(var/turf/T in oview(distance,A))
							if(!(A in T.contents))
								if((abs(T.x - A.x) + abs(T.y - A.y)) <= distance && !istype(T,/turf/Void/)) L += T
						if(subtract)
							for(var/turf/T in oview(subtract,A))
								if(!(A in T.contents))
									if((abs(T.x - A.x) + abs(T.y - A.y)) <= subtract && !istype(T,/turf/Void/)) L -= T
					else
						for(var/turf/T in view(distance,A))
							if((abs(T.x - A.x) + abs(T.y - A.y)) <= distance && !istype(T,/turf/Void/)) L += T
						if(subtract)
							for(var/turf/T in view(subtract,A))
								if((abs(T.x - A.x) + abs(T.y - A.y)) <= subtract && !istype(T,/turf/Void/)) L -= T
			//Remove for LoS
			for(var/dr in list(NORTH,SOUTH,EAST,WEST))
				var/turf/T = get_step(A,dr)
				if(T && !istype(T,/turf/Void/))
					var/remove = 0
					if(T&&LoS==TRUE&&T.density)
						L -= T
						remove = 1
					var/mob/M = locate(/mob) in T.contents
					if(M)
						if(istype(M,/Pokemon/Fake/DoubleTeam))
							if(M:Owner!=A)
								remove = 1
						else
							remove = 1
					for(var/o=1, o<=distance-1, o++)
						T = get_step(T,dr)
						if(T && !istype(T,/turf/Void/))
							if(T && LoS==TRUE && remove)
								L -= T
							if(T && LoS==TRUE && T.density)
								L -= T
								remove = 1
							var/mob/E = locate(/mob) in T.contents
							if(E)
								if(istype(E,/Pokemon/Fake/DoubleTeam))
									if(E:Owner!=A)
										remove = 1
								else
									remove = 1
						else break

// ==================================================
// VISUAL EFFECT OBJECTS
// ==================================================

obj/Techs
	BattleTerrain
		New(turf/T, TerrainType)
			..()
			loc = T

	BodySlam
		icon = 'icons/Attacks/Spikes.dmi'
	FireFang
		icon = 'icons/Attacks/Spikes.dmi'
	SecretPower
		icon = 'icons/Attacks/Spikes.dmi'
	DoubleEdge
		icon = 'icons/Attacks/Spikes.dmi'
	FuryAttack
		icon = 'icons/Attacks/Spikes.dmi'
	Absorb
		icon = 'icons/Attacks/Spikes.dmi'
	HeatCrash
		icon = 'icons/Attacks/Spikes.dmi'
	AerialAce
		icon = 'icons/Attacks/Spikes.dmi'
	Fly
		icon = 'icons/Attacks/Fly.dmi'
		layer =  MOB_LAYER - 1
		pixel_y = -8
	DrillPeck
		icon = 'icons/Attacks/Spikes.dmi'
	Toxic
		icon = 'icons/Attacks/Spikes.dmi'
	Hypnosis
		icon = 'icons/Attacks/Spikes.dmi'
	Surf
		icon = 'icons/Attacks/Surf.dmi'
		layer = EFFECTS_LAYER
		pixel_x = 20
		pixel_y = -16
		New(turf/T,mob/M,time=1)
			if(T) src.loc = T
			else  if(M)src.loc = M.loc
			if(M)src.dir = M.dir
			switch(src.dir)
				if(SOUTH)
					src.loc = locate(src.x-1,src.y-1,src.z)
				if(NORTH)
					src.loc = locate(src.x-1,src.y+0,src.z)
				if(EAST)
					src.loc = locate(src.x-1,src.y-1,src.z)
				if(WEST)
					src.loc = locate(src.x-2,src.y-1,src.z)
			sleep(2)
			spawn(time)del(src)
	DragonDance
		icon = 'icons/Attacks/Spikes.dmi'
	BellyDrum
		icon = 'icons/Attacks/Spikes.dmi'
	Recover
		icon = 'icons/Attacks/Spikes.dmi'
	DarkVoid
		icon = 'icons/Attacks/DarkVoid.dmi'
		layer = TURF_LAYER + 1
		pixel_x = 0
		pixel_y = 0
		New()
			var/num = rand(0,5)
			icon_state = "[num]"
			..()
	DazzlingGleam
		icon = 'icons/Attacks/Dazzling Gleam.dmi'
		pixel_x = -6
		pixel_y = 12
	HydroPump
		icon = 'icons/Attacks/Hydro Pump.dmi'
		New(turf/T,mob/M,time=8)
			src.loc = T
			src.dir = M.dir
			switch(src.dir)
				if(NORTH)
					src.loc = locate(src.x,src.y+1,src.z)
					src.pixel_x = -16
				if(SOUTH)
					src.loc = locate(src.x,src.y-3,src.z)
				if(EAST)
					src.loc = locate(src.x+1,src.y-1,src.z)
				if(WEST)
					src.loc = locate(src.x-2,src.y-1,src.z)
			sleep(2)
			spawn(time)del(src)
	PetalBlizzard
		icon = 'icons/Attacks/Petal Blizzard.dmi'
		pixel_x = -46
		pixel_y = -110

obj/PowerUps
	Plus
	Minus


// ==================================================
// BATTLE EFFECTS
// ==================================================

obj/BattleEffects
	var
		Owner
		Source
		Countdown = 0
		Active = 0
		AttackUp
	New(OwnerQ=null, Pokemon/SourceQ=null, Timer=0)
		..()
		Owner = OwnerQ
		Source = SourceQ
		Countdown = Timer
	proc
		Activate()
			return

obj/BattleEffects
	Cont
		Frozen
		Poison
		Burn
		Paralyze
		Sleep
	Special
		RivalPrey
		RivalHunter
		AuraBreak
		Substitute
		Mimic
		Henshin
		Feint
		Confusion
		Flinch
		FakeOut
	Temp
		Endure
		Minimize
		DefenseCurl
		HelpingHand
		DestinyBond
		WaterSport
		Foresight
		SmackDown
		LightScreen
		Reflect
		SafeGuard
		FocusEnergy
		Forcers
			PetalDance
			Dive
			Fly
			Dig
			Solarbeam
			FocusPunch
			Rollout

		Buff
			OneAttack
				Activate()
					var/Pokemon/M = src.Owner
					var/Pokemon/W = src.Source
					if(src.Countdown>0)
						src.Countdown--
						if(!src.Active)
							if(AttackUp)
								W << "Can not raise [M]'s Attack anymore!"
								del(src)
							else
								Battlers(M) << output("<span class=\"buff\">[M]'s Attack RAISED by one stage</span>","battle_output")
								src.Active = 1
					else	del(src)
			OneDefense
			OneSpAttack
			OneSpDefense
			OneAccuracy
			OneEvasion
			OneMP
			OnePP
			TwoAttack
			TwoDefense
			TwoSpAttack
			TwoSpDefense
			TwoAccuracy
			TwoEvasion
			TwoMP
			TwoPP
			MaxAttack

		DeBuff
			OneAttack
			OneDefense
			OneSpAttack
			OneSpDefense
			OneAccuracy
			OneEvasion
			OneMP
			OnePP
			TwoAttack
			TwoDefense
			TwoSpAttack
			TwoSpDefense
			TwoAccuracy
			TwoEvasion
			TwoMP
			TwoPP

		Counter
			Counter
			MirrorCoat
			MetalBurst
			SuckerPunch

		End
			BadPoison
			AquaRing
			Encore
			Taunt
			FlashFire
			Yawn
			Teleport
			Wrap
			FireSpin
			Whirlpool
			LeechSeed
			ShadowTag
		EndRound
			Wish


// ==================================================
// OTHER BATTLE OBJECTS
// ==================================================

obj/Battle
	Charging


obj/BattleObj
	Traps
		Spikes
			var
				Owner
				SpikesLevel = 1
					var/MultiDmg = 8
					switch(SpikesLevel)
						if(1) MultiDmg = 8
						if(2) MultiDmg = 6
						if(3) MultiDmg = 4


// ==================================================
// MISSING PROCS
// ==================================================

proc/HideIcon(atom/A)
	if(A)
		A.invisibility = 100
	return


mob/proc/AddWeather(WeatherType, Duration=5)
	if(mahTurn)
		mahTurn.Weather = WeatherType
		mahTurn.WeatherCount = Duration
	return


// ==================================================
// MAP PLACEHOLDER
// ==================================================

turf/Void
