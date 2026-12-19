Abilities
	parent_type = /obj/
	proc
		Use(Activation="None",Pokemon/P=null,Pokemon/M=null,techs/E=null)//P is player, M is enemy
			return 0
		UseFromDamage(Pokemon/P=null,Pokemon/M=null,techs/E=null)
			return 0
		UseBeforeAttack(Pokemon/P=null,Pokemon/M=null,techs/E=null)
			return 0
		CanActivate(Activation="None",Pokemon/P=null,Pokemon/M=null)
			return 1
		Reset(Pokemon/P=null,Pokemon/M=null)
			return 0

	Static
		name = "Static"
		desc = "Contact with the Pokémon may cause paralysis."
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "Contact")
				if(P&&M&&E)
					if(E.MakesContact)
						M.StatusEffect(P,"Paralyze",15)
			return 0

	Drizzle
		name = "Drizzle"
		desc = "The Pokémon makes it rain when it enters a battle."
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "Match Start")
				if(P&&ismob(P))
					P.mahTurn.Weather = "Rainy"
					if(P.Species == "Kyogre")
						P.mahTurn.WeatherCount = 50
					else
						P.mahTurn.WeatherCount = 5
					sleep(2)
			return 0
	GrassySurge
		name = "Grassy Surge"
		desc = "Turns the entire field into Grassy Terrain for 5 turns when the Pokémon enters a battle."
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "Match Start")
				if(P&&ismob(P))
					P.mahTurn.Terrain = "Grassy"
					if(P.Effect.Bonus == "TerrainExtender")
						P.mahTurn.TerrainCount = 8
					else
						P.mahTurn.TerrainCount = 5
					sleep(2)

					var/swapmap/A = P.mahTurn.map
					if(A)
						for(var/turf/T in A.AllTurfs(A.z1))
							if(!istype(T,/turf/Void))
								new/obj/Techs/BattleTerrain(T, "Grassy")
			return 0
	LightningRod
		name = "Lightning Rod"
		desc = "The Pokémon draws in all Electric-type moves near it to raise Sp. Atk."
		UseBeforeAttack(Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(P&&ismob(P)&&M&&ismob(M)&&E&&istype(E,/techs/))
				if(E.Type == "Electric" && !P.SameTeam(M))
					Battlers(P) << output("<span class=\"attack\">[P]'s <span class=\"Electric\">Lightning Rod</span> redirected <span class=\"Electric\">[E.name]</span>!</span>","battle_output")
					return 1
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "Attacking")
				if(P&&M&&E)
					if(P!=M && E.Type=="Electric")
						Battlers(P) << output("<span class=\"attack\">[P]'s <span class=\"Electric\">[src.name]</span> raised [P.name]'s Special Attack</span>!</span>","battle_output")
						var/obj/BattleEffects/Temp/Buff/OneSpAttack/Q = new(P,,6)
						new/obj/PowerUps/Plus(P.loc)
						Q.loc = P
						Q.Activate()
						return 1
			return 0

	WaterVeil
		name = "Water Veil"
		desc = "Prevents the Pokémon from getting a burn."
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(P&&ismob(P))
				for(var/obj/BattleEffects/Cont/Burn/B in P.contents)
					del(B)
			return 0
		CanActivate(Activation="None",Pokemon/P=null,Pokemon/M=null)
			if(Activation)
				if(Activation=="Burn")
					return 0
			return 1

	BadDreams
		name = "Bad Dreams"
		desc = "Deals damage to every sleeping Pokémon in vicinity."
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "End Round")
				var/list/ATList = GetAOE(P,distance=2)
				for(var/Pokemon/N in ATList)
					if(P!=N && !P.SameTeam(N))
						for(var/obj/BattleEffects/Cont/Sleep/B in N.contents)
							P.PureDamage(N,round(N.HP.max/8))
			return 0
	DrySkin
		name = "Dry Skin"
		desc = "Reduces HP if it is hot. Water restores HP."
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "Turn End")
				if(P&&ismob(P))
					if(P.mahTurn&&P.mahTurn.Weather)
						switch(P.mahTurn.Weather)
							if("Sunny")
								P.PureDamage(P,round(P.HP.max/8))
							if("Rainy")
								P.HP.Add(round(P.HP.max/8))
			if(Activation == "Attacking")
				if(P&&M&&E)
					if(P!=M && E.Type=="Water")
						Battlers(P) << output("<span class=\"attack\">[P]'s <span class=\"Water\">Dry Skin</span> absorbed <span class=\"Water\">[E.name]</span>!</span>","battle_output")
						P.HP.Add(round(P.HP.max/4))
						return 1
			return 0

	Truant
		name = "Truant"
		desc = "Every other turn, Pokemon will lose 3 PP and MP"
		var/tmp/Active = 0
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "Turn Start")
				if(P&&ismob(P))
					if(!Active)
						Active = 1
						P.PP.cur -= 3
						P.MP.cur -= 3
					else
						Active = 0
			return 0
		Reset()
			Active = 0
			return 0

	Moxie
		name = "Moxie"
		desc = "Raises Attack one stage upon KOing a Pokémon."
		Use(Activation,Pokemon/P=null,Pokemon/M=null,techs/E=null)
			if(Activation == "Kill Opponent")
				if(P&&ismob(P))
					Battlers(P) << output("<span class=\"attack\">[P]'s <span class=\"Normal\">Moxie</span> has made them stronger!</span>","battle_output")
					var/obj/BattleEffects/Temp/Buff/OneAttack/A = new(P,,6)
					A.loc = P
					A.Activate()