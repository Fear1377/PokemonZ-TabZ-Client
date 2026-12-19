techs
	parent_type = /obj
	mouse_opacity = 2

	var
		screenlocation
		cdIcon = 'icons/Battle/Cooldown.png'

	var/tmp
		Range = 0
		Center = 0
		Charge = 0
		PP = 0
		MP = 0
		AreaOfAttack = 0
		SquareSize = 0
		Power = 0
		Type = "Normal"
		Accuracy = 100
		Shape = "Normal"
		Projectile = 0
		Leech = 0
		Cooldown = 0
		AtType = "Physical"
		Hidden = 0
		FriendlyFire = 1
		TurnUsable = 0
		AreaSub = 0
		LineofSight = TRUE
		SubType = "None"
		MakesContact = FALSE
		TypeOfDamage = "Regular"

	proc
		Skill(Pokemon/U, Pokemon/T, turf/O)
			return

		AccuCheck(Pokemon/U, Pokemon/T)
			return 1

	BodySlam
		name = "Body Slam"
		icon = 'icons/AttackCards/Body Slam.dmi'
		PP = 4
		Range = 1
		Power = 85
		desc = "30% chance to paralyze the target."
		MakesContact = TRUE

		Skill(Pokemon/U, Pokemon/T)
			..()
			if(T)
				if(src.AccuCheck(U,T))
					new/obj/Techs/BodySlam(T.loc,U,4)
					T.StatusEffect(U,"Paralyze",U.AbiProbCheck(30,T))
					U.Damage(T,src.Power,src)
			return


	FireFang
		icon = 'icons/AttackCards/Fire Fang.dmi'
		name = "Fire Fang"
		PP = 4
		Range = 1
		Power = 65
		Accuracy = 95
		Type = "Fire"
		desc = "10% chance to flinch the target and 10% to burn the target."
		MakesContact = TRUE
		Skill(Pokemon/U,Pokemon/T)
			..()
			if(T)
				if(src.AccuCheck(U,T))
					new/obj/Techs/FireFang(T.loc,U,9)
					T.StatusEffect(U,"Burn",U.AbiProbCheck(10,T))
					T.StatusEffect(U,"Flinch",U.AbiProbCheck(10,T))
					U.Damage(T,src.Power,src)
			return

	SecretPower
		icon = 'icons/AttackCards/Secret Power.dmi'
		name = "Secret Power"
		PP = 5
		Power = 70
		Accuracy = 100
		Range = 1
		Type = "Normal"
		AtType = "Physical"
		desc = "Has a 90% chance to cause an additional effect depending on the user's environment."
		Skill(Pokemon/U,Pokemon/T)
			..()
			Cooldown = 2
			src.overlays += src.cdIcon
			if(T)
				if(src.AccuCheck(U,T))
					new/obj/Techs/SecretPower(T.loc,U,6)
					U.Damage(T,src.Power,src)

					if(prob(U.AbiProbCheck(30,T)))
						var/Effect = GetSecretPowerEffect(U)

						switch(Effect)
							if("Sleep")
								T.StatusEffect(U,"Sleep",100,rand(1,3))
							if("Flinch")
								T.StatusEffect(U,"Flinch",100)
							if("Paralyze")
								T.StatusEffect(U,"Paralyze",100)
							if("Poison")
								T.StatusEffect(U,"Poison",100)
							if("Badly Poison")
								T.StatusEffect(U,"Badly Poison",100)
							if("Burn")
								T.StatusEffect(U,"Burn",100)
							if("Freeze")
								T.StatusEffect(U,"Freeze",100)
							if("Confuse")
								T.StatusEffect(U,"Confuse",100)
							if("OneAccuracy")
								var/obj/BattleEffects/Temp/DeBuff/OneAccuracy/P = new(T,U,6)
								P.loc = T
								P.Activate()

							if("OneMP")
								if(GetMoveEnvironment(U)["Terrain"] == "Electric")
									var/obj/BattleEffects/Temp/Buff/OneMP/P = new(U,,6)
									P.loc = U
									P.Activate()
								else
									var/obj/BattleEffects/Temp/DeBuff/OneMP/P = new(T,U,6)
									P.loc = T
									P.Activate()

							if("TwoMP")
								var/obj/BattleEffects/Temp/DeBuff/TwoMP/P = new(T,U,6)
								P.loc = T
								P.Activate()
							if("OnePP")
								var/obj/BattleEffects/Temp/Buff/OnePP/P = new(U,,6)
								P.loc = U
								P.Activate()
							if("OneSpAttack")
								var/obj/BattleEffects/Temp/Buff/OneSpAttack/P = new(U,,6)
								P.loc = U
								P.Activate()
							if("Knockback")
								U.PushBack(T,2)
			return


	DoubleEdge
		icon = 'icons/AttackCards/Double Edge.dmi'
		name = "Double-Edge"
		PP = 6
		Range = 1
		Power = 120
		TurnUsable = 2
		Accuracy = 100
		desc = "Has 1/3 recoil and knockback."
		MakesContact = TRUE
		Skill(Pokemon/U,Pokemon/T)
			..()
			if(T)if(src.AccuCheck(U,T))
				new/obj/Techs/DoubleEdge(T.loc,U,5)
				U.Damage(T,src.Power,src,recoil=3)
				spawn()U.PushBack(U,1)
				U.PushBack(T,2)
			return

	FuryAttack
		icon = 'icons/AttackCards/Fury Attack.dmi'
		name = "Fury Attack"
		PP = 4
		Range = 1
		Power = 15
		Accuracy = 85
		desc = "Hits 2-5 times in one turn."
		MakesContact = TRUE
		Skill(Pokemon/U,Pokemon/T)
			..()
			if(T)
				if(src.AccuCheck(U,T))
					for(var/i=1,i<=MultiHit(U),i++)
						if(T&&!T.isDead)
							new/obj/Techs/FuryAttack(T.loc,U,6)
							U.Damage(T,src.Power,src)
						else break
			return

	Absorb
		icon = 'icons/AttackCards/Absorb.dmi'
		PP = 3
		Range = 2
		Power = 20
		Type = "Grass"
		Leech = 50
		AtType = "Special"
		desc = "Leeches 50% of the damage dealt."
		Skill(Pokemon/U,Pokemon/T)
			..()
			if(T)if(src.AccuCheck(U,T))
				new/obj/Techs/Absorb(T.loc,U,9)
				U.Damage(T,src.Power,src)
			return

	HeatCrash
		icon = 'icons/AttackCards/Heat Crash.dmi'
		name = "Heat Crash"
		PP = 4
		Range = 1
		Type = "Fire"
		Power = 0
		desc = "The user slams its target with its flame-covered body. The more the user outweighs the target, the greater this move's power."
		MakesContact = TRUE
		Skill(Pokemon/U,Pokemon/T)
			..()
			if(T)
				if(src.AccuCheck(U, T))
					new/obj/Techs/HeatCrash(T.loc, U, 5)
					var/FalsePower = 120
					if(T.Weight > 0) // Prevents division-by-zero runtime errors
						var/Percentage = (T.Weight / U.Weight) * 100
						if(Percentage > 50)
							FalsePower = 40
						else if(Percentage > 33.34)
							FalsePower = 60
						else if(Percentage > 25)
							FalsePower = 80
						else if(Percentage > 20)
							FalsePower = 100
						// Anything 20% or less stays at the default 120
					U.Damage(T, FalsePower, src)

	AerialAce
		icon = 'icons/AttackCards/Aerial Ace.dmi'
		name = "Aerial Ace"
		PP = 4
		Range = 3
		Accuracy = 100
		Shape = "Line"
		Power = 60
		Type = "Flying"
		AtType = "Physical"
		desc = "The user lunges forward in an attack that never misses."
		MakesContact = TRUE
		Skill(Pokemon/U,Pokemon/T,turf/O)
			..()
			if(T)
				new/obj/Techs/AerialAce(T.loc,U,7)
				U.Damage(T,src.Power,src)
				U.BattleTP(T,"Front")
			return

	Fly
		icon = 'icons/AttackCards/Fly.dmi'
		name = "Fly"
		Type = "Flying"
		AtType = "Physical"
		PP = 5
		Charge = 1
		Power = 90
		Accuracy = 95
		TurnUsable = 2
		Range = 0
		Center = 1
		AreaOfAttack = 1
		desc = "The user flies up into the sky on the first turn, then attacks on the next turn."
		MakesContact = TRUE
		Skill(Pokemon/U)
			..()
			if(U.Charging)
				Cooldown = 4
				src.overlays += src.cdIcon
				U.Charging = null
				HideIcon(U)
				var/obj/BattleEffects/Temp/Buff/A = locate(/obj/BattleEffects/Temp/Buff/TwoMP) in U.contents
				if(A)	del(A)
				if(U&&U.client)for(var/obj/Battle/Charging/W in U.client.screen)
					del(W)
				var/obj/Forced = locate(/obj/BattleEffects/Temp/Forcers/Fly/) in U.contents
				if(Forced) del(Forced)
				if(locate(/obj/BattleEffects/Temp/SmackDown/) in U.contents)
					return
				U.AOE(AreaOfAttack)
				new/obj/Techs/Fly(U.loc,U,8)
				for(var/turf/T in U.attackarea)
					for(var/Pokemon/M in T.contents)
						if(src.AccuCheck(U,M))
							U.Damage(M,src.Power,src)
			else
				new/obj/Techs/Fly(U.loc,U,8)
				if(U&&U.client)new/obj/Battle/Charging(U.client)
				var/obj/BattleEffects/Temp/Forcers/Fly/P = new(U,,2)
				var/obj/BattleEffects/Temp/Buff/TwoMP/Q = new(U,,3)
				Q.loc = U
				Q.Activate()
				P.loc = U
				src.PP = 5
				HideIcon(U)
				U.Charging = src
			return

	DrillPeck
		icon = 'icons/AttackCards/Drill Peck.dmi'
		name = "Drill Peck"
		PP = 4
		Range = 3
		Shape = "Line"
		Power = 80
		Type = "Flying"
		desc = "Attacks all from user to selected area."
		LineofSight = FALSE
		MakesContact = TRUE
		Skill(Pokemon/U,Pokemon/K,turf/O)
			..()
			new/obj/Techs/DrillPeck(get_step(U,U.dir),U,10)
			if(K)
				O = K.loc
			for(var/turf/T in block(locate(U.x,U.y,U.z),locate(O.x,O.y,O.z)))
				if(T!=U.loc)
					for(var/Pokemon/M in T.contents)
						if(M!=U)
							if(src.AccuCheck(U,M))
								U.Damage(M,src.Power,src)
			return

	Spikes
		icon = 'icons/AttackCards/Spikes.dmi'
		name = "Spikes"
		PP = 5
		Center = 1
		AreaOfAttack = 3
		Type = "Ground"
		AtType = "Status"
		desc = "Creates spikes that are invisible to the opponent and will damage anyone when stepped on."
		Skill(Pokemon/U)
			..()
			Cooldown = 2
			src.overlays += src.cdIcon
			U.AOE(AreaOfAttack)
			for(var/i=0,i<=5,i++)
				var/turf/T = pick(U.attackarea)
				U.attackarea -= T
				if(istype(T,/turf/Void/))
					T = pick(U.attackarea)
				if(!istype(T,/turf/Void/))
					var/obj/BattleObj/Traps/Spikes/TS = locate(/obj/BattleObj/Traps/Spikes/) in T.contents
					if(!TS)
						var/obj/BattleObj/Traps/Spikes/X = new(rand(4,6))
						U.TrapList += X
						X.loc = T
						X.Owner = U
						if(U.team)
							U.team.players << image('icons/Attacks/Spikes.dmi',X,,EFFECTS_LAYER)
						else
							U << image('icons/Attacks/Spikes.dmi',X,,EFFECTS_LAYER)
					else
						if(TS.SpikesLevel == 1)
							TS.SpikesLevel = 2
							if(U.team)
								U.team.players << image('icons/Attacks/Spikes.dmi',TS,"Lv 2",EFFECTS_LAYER)
							else
								U << image('icons/Attacks/Spikes.dmi',TS,"Lv 2",EFFECTS_LAYER)
						else
							TS.SpikesLevel = 3
							if(U.team)
								U.team.players << image('icons/Attacks/Spikes.dmi',TS,"Lv 3",EFFECTS_LAYER)
							else
								U << image('icons/Attacks/Spikes.dmi',TS,"Lv 3",EFFECTS_LAYER)
			return

	Toxic
		icon = 'icons/AttackCards/Toxic.dmi'
		PP = 6
		Range = 2
		Accuracy = 90
		Type = "Poison"
		AtType = "Status"
		desc = "Badly poisons the target."
		Skill(Pokemon/U,Pokemon/T)
			..()
			Cooldown = 5
			src.overlays += src.cdIcon
			if(T)if(src.AccuCheck(U,T) || (U.Type1=="Poison" || U.Type2=="Poison"))
				new/obj/Techs/Toxic(T.loc,U,12)
				T.StatusEffect(U,"Badly Poison",100)
			return

	Hypnosis
		icon = 'icons/AttackCards/Hypnosis.dmi'
		PP = 5
		Range = 3
		Accuracy = 55
		Shape = "Line"
		AtType = "Status"
		Type = "Psychic"
		desc = "Confuses the target."
		Skill(Pokemon/U,Pokemon/T)
			..()
			Cooldown = 3
			src.overlays += src.cdIcon
			if(T)if(src.AccuCheck(U,T))
				new/obj/Techs/Hypnosis(T.loc,U,10)
				T.StatusEffect(U,"Sleep",100,rand(1,3))
			return

	DragonDance
		icon = 'icons/AttackCards/Dragon Dance.dmi'
		PP = 6
		Center = 1
		Type = "Dragon"
		AtType = "Status"
		TurnUsable = 3
		desc = "Boosts user's Attack and Movement by 1 stage."
		Skill(Pokemon/U)
			..()
			Cooldown = 3
			src.overlays += src.cdIcon
			new/obj/Techs/DragonDance(U.loc,U,8)
			var/obj/BattleEffects/Temp/Buff/OneAttack/P = new(U,,6)
			var/obj/BattleEffects/Temp/Buff/OneMP/Y = new(U,,4)
			new/obj/PowerUps/Plus(U.loc)
			P.loc = U
			P.Activate()
			Y.loc = U
			Y.Activate()
			return

	BellyDrum
		icon = 'icons/AttackCards/Belly Drum.dmi'
		name = "Belly Drum"
		PP = 6
		Center = 1
		AtType = "Status"
		TurnUsable = 3
		desc = "User loses 50% max HP. Maximizes Attack."
		Skill(Pokemon/U)
			..()
			var/LifeDrain = round(U.HP.max/2)
			if(U.HP.cur > LifeDrain)
				Cooldown = 5
				src.overlays += src.cdIcon
				U.PureDamage(U,LifeDrain)
				new/obj/Techs/BellyDrum(U.loc,U,8)
				new/obj/PowerUps/Plus(U.loc)
				var/obj/BattleEffects/Temp/Buff/MaxAttack/P = new(U,U,6)
				P.loc = U
				P.Activate()
				var/obj/BattleEffects/Temp/Buff/OnePP/S = new(U,,6)
				S.loc = U
				S.Activate()
			else
				U << output("You don't have enough Health!","battle_output")
			return

	Recover
		icon = 'icons/AttackCards/Recover.dmi'
		name = "Recover"
		PP = 6
		Center = 1
		Range = 0
		TurnUsable = 2
		Type = "Psychic"
		AtType = "Status"
		desc = "Heals 45% of user's max HP."
		Skill(Pokemon/U,Pokemon/T)
			..()
			if(T)
				Cooldown = 5
				src.overlays += src.cdIcon
				new/obj/Techs/Recover(T.loc,U,9)
				var/heal = round(T.HP.max*0.45)
				U.Heal(T,round(heal))
			return

	Wish
		icon = 'icons/AttackCards/Wish.dmi'
		name = "Wish"
		PP = 6
		Center = 1
		Range = 4
		Type = "Normal"
		AtType = "Status"
		desc = "Heals 35% of user's max HP."
		FriendlyFire = 0
		LineofSight = FALSE
		TurnUsable = 2
		Skill(Pokemon/U,Pokemon/T)
			..()
			if(T)
				Cooldown = 5
				src.overlays += src.cdIcon
				var/obj/BattleEffects/Temp/EndRound/Wish/P = new(U,T,2)
				P.loc = T
			return

	SunnyDay
		icon = 'icons/AttackCards/Sunny Day.dmi'
		name = "Sunny Day"
		PP = 6
		Range = 0
		Center = 1
		Type = "Fire"
		AtType = "Status"
		desc = "Summons sunlight for 5 turns."
		Skill(Pokemon/U)
			..()
			Cooldown = 15
			src.overlays += src.cdIcon
			U.mahTurn.Weather = "Sunny"
			U.mahTurn.WeatherCount = 5
			for(var/Pokemon/P in Battlers(U))
				P.AddWeather()
			sleep(2)
			return
	RainDance
		icon = 'icons/AttackCards/Rain Dance.dmi'
		name = "Rain Dance"
		PP = 6
		Range = 0
		Center = 1
		Type = "Water"
		AtType = "Status"
		desc = "Summons rain for 5 turns."
		Skill(Pokemon/U)
			..()
			Cooldown = 15
			src.overlays += src.cdIcon
			U.mahTurn.Weather = "Rainy"
			U.mahTurn.WeatherCount = 5
			for(var/Pokemon/P in Battlers(U))
				P.AddWeather()
			sleep(2)
			return
	DarkVoid
		icon = 'icons/AttackCards/Dark Void.dmi'
		PP = 6
		TurnUsable = 3
		Center = 1
		AreaOfAttack = 4
		Accuracy = 80
		AtType = "Status"
		Type = "Dark"
		desc = "Large area of sleep."
		Skill(Pokemon/U)
			..()
			Cooldown = 2
			src.overlays += src.cdIcon
			U.AOE(AreaOfAttack)
			flick("Attack",U)
			spawn()new/obj/Techs/DarkVoid(U.loc,U,15)
			for(var/turf/T in U.attackarea)
				spawn()new/obj/Techs/DarkVoid(T,U,15)
				for(var/Pokemon/M in T.contents)
					if(src.AccuCheck(U,M))
						M.StatusEffect(U,"Sleep",100,rand(1,3))
						spawn(5)U.Damage(M,src.Power,src)
			return
	HydroPump
		icon = 'icons/AttackCards/Hydro Pump.dmi'
		name = "Hydro Pump"
		PP = 6
		Range = 3
		Shape = "Line"
		Power = 110
		TurnUsable = 2
		Accuracy = 80
		Type = "Water"
		AtType = "Special"
		desc = "Attacks all from user to selected area."
		LineofSight = FALSE
		Skill(Pokemon/U,Pokemon/K,turf/O)
			..()
			Cooldown = 2
			src.overlays += src.cdIcon
			if(K)
				O = K.loc
			var/list/blockT = block(locate(U.x,U.y,U.z),locate(O.x,O.y,O.z))
			if(U.dir==NORTH||U.dir==EAST)	blockT = reverseList(blockT)
			new/obj/Techs/HydroPump(U.loc,U,10)
			var/tmp/list/attacked = list()
			for(var/turf/T in blockT)
				if(T!=U.loc)
					for(var/Pokemon/M in T.contents)
						if(M!=U && !attacked.Find(M))
							if(src.AccuCheck(U,M))
								attacked.Add(M)
								U.Damage(M,src.Power,src)
								U.PushBack(M,1)
			return
	PetalBlizzard
		icon = 'icons/AttackCards/Petal Blizzard.dmi'
		name = "Petal Blizzard"
		PP = 6
		Range = 0
		Center = 1
		SquareSize = 3
		Shape = "Self Square"
		Type = "Grass"
		Power = 90
		Accuracy = 100
		desc = "Deals damage."
		Skill(Pokemon/U,Pokemon/T,turf/O)
			..()
			Cooldown = 3
			src.overlays += src.cdIcon
			new/obj/Techs/PetalBlizzard(O,U,15)
			U.attackarea = GetArea(O,src.SquareSize,0,"Self Square")
			for(var/turf/Tu in U.attackarea)
				var/Pokemon/M = locate(/mob) in Tu.contents
				if(M&&M!=U)
					if(src.AccuCheck(U,M))
						U.Damage(M,src.Power,src)
			return
	Surf
		icon = 'icons/AttackCards/Surf.dmi'
		PP = 5
		Range = 1
		SquareSize = 3
		Type = "Water"
		AtType = "Special"
		Power = 90
		Accuracy = 100
		desc = "Deals damage."
		Skill(Pokemon/U,Pokemon/T,turf/O)
			..()
			//Cooldown = 2
			//src.overlays += src.cdIcon
			new/obj/Techs/Surf(O,U,10)
			U.attackarea = GetArea(O,src.SquareSize,0,"Square",Ref=U)
			for(var/turf/Tu in U.attackarea)
				var/Pokemon/M = locate(/mob) in Tu.contents
				if(M)
					if(src.AccuCheck(U,M))
						U.Damage(M,src.Power,src)
			return