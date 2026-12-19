"""Session-local player identity from the game portrait, verified against the battle party."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import blake2s
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
import time

import numpy as np
from PIL import Image

from forest_priority import FACES, OWN_FACES
from precise_hit import gauges

ART_BOX = (391, 468, 573, 581)
# Exact bytes of the raw field panel and the single green gauge from two
# independently resolved encounters. Unknown art fails closed.
STARTER_SIGNATURES = {
    # Ninjask's field portrait appears in nav-before and return-from-healer.
    # next-real-fight supplies its matching sole green roster portrait.
    "Ninjask": ("d7b2e8608803643c72e4d0c7f2e0b0eca43b37a085cf0ba23c9042838d14175b",
                "4b86462f0a6924cb3a96a066f0a6c131530648b65afcaa515e6f701355a507d7"),
    "Chingling": ("bd931315b4c251e72aea92eb5f1a9f6029197d3dfbdd081278ffa3aef0f02411",
                  "91e635bdedb7cef4de87b56faa9be8502e8d45fb640f57a09a8e250883583302"),
    "Igglybuff": ("1657350d3f8f324c22cd7fedb1b5a6341826ef7165ab802e9ee860e39db0ea76",
                  "aabfc46ab9b1f481c22d13defe119a49d2682621e9df0ab5a2d5a75676e9bc02"),
    "Pichu": ("77d3d68d95e8486ea5b3cfba95dc443bc2eab08eb30786f99d8ad6fca5b2a643",
              "f54dc539d737b179ffbd08b18879b66af4b97bde1cb287272b93c835b26ac78f"),
}
REFERENCE = Path(__file__).with_name("combat-reference")
ROSTER = {"Budew": OWN_FACES[0], "Roselia": OWN_FACES[1], "Nincada": FACES["Nincada"]}
with Image.open(REFERENCE/'magby-roster.png') as reference:
    ROSTER['Magby']=np.asarray(reference.convert('RGB')).copy()


@lru_cache(maxsize=1)
def field_art():
    result = {}
    for species in ROSTER:
        with Image.open(REFERENCE / f"{species.lower()}-field-art.png") as img:
            result[species] = np.asarray(img.convert("RGB"), dtype=np.int16)
    return result


def field_species(frame):
    if frame.size != (960, 608):
        return None
    panel = frame.crop(ART_BOX).convert("RGB")
    signature = blake2s(panel.tobytes()).hexdigest()
    matched = [name for name,(field,_) in STARTER_SIGNATURES.items() if field==signature]
    if matched:
        return matched[0] if len(matched)==1 else None
    image = panel.resize((72,44), Image.Resampling.BILINEAR)
    pixels = np.asarray(image, dtype=np.int16)
    scores = sorted((float(np.abs(pixels - ref).mean()), name) for name, ref in field_art().items())
    score, species = scores[0]
    return species if score <= 9 and scores[1][0] - score >= 10 else None


@lru_cache(maxsize=2)
def chooser_art(species='nincada'):
    with Image.open(REFERENCE / f'{species}-chooser.png') as img:
        pixels = np.asarray(img.convert("RGB"),dtype=np.int16)
    foreground = pixels.min(axis=2)<150
    return pixels,foreground


def nincada_chooser_slot(frame):
    """Find the recorded Nincada icon on the verified character selector."""
    return chooser_slot(frame,'nincada')


def chooser_slot(frame,species):
    if frame.size != (960,608):
        return None
    reference,foreground=chooser_art(species)
    pixels=np.asarray(frame,dtype=np.int16)
    height,width=reference.shape[:2]
    scores=[]
    for index in range(3):
        top=121+184*index
        score=min(float(np.abs(pixels[top+y:top+y+height,451+x:451+x+width][foreground]
                               -reference[foreground]).mean())
                  for y in range(-22,23) for x in range(-4,5))
        scores.append((score,index+1))
    ordered=sorted(scores)
    # Slot artwork shifts within the card, and the browser stream may soften it.
    best, slot = ordered[0]
    runner_up = ordered[1][0]
    return slot if best < 26 <= runner_up and runner_up - best > 14 else None


def matching_party_slots(species, portraits):
    if species in STARTER_SIGNATURES:
        digest = STARTER_SIGNATURES[species][1]
        return [i for i,face in enumerate(portraits)
                if face.shape==(20,21,3) and blake2s(face.tobytes()).hexdigest()==digest]
    expected = ROSTER.get(species)
    if expected is None:
        return []
    return [i for i, face in enumerate(portraits)
            if face.shape == expected.shape and np.mean(face != expected) < .12]


@dataclass
class PlayerIdentity:
    session: str
    path: Path | None = None
    species: str | None = None
    unrecognized_field_frames: int = 0
    saw_field: bool = False
    solo_portrait: object = None

    def remember(self, species):
        if species==self.species and (species is not None or self.saved().get('species') is None):
            return
        self.species = species
        self.publish({'species':species})

    def publish(self, profile):
        if self.path is None:
            return
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({**profile,'session':self.session},stream)
            temporary.replace(self.path)
        except OSError:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def saved(self):
        if self.path is None:
            return {}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(saved,dict) or saved.get("session") != self.session:
            return {}
        if not isinstance(saved.get('species'),(str,type(None))):
            saved.pop('species',None)
        return saved

    def remembered(self):
        return self.saved().get('species',self.species)

    def share_solo_entry(self, portrait):
        profile=self.saved()
        if portrait is None:
            if 'soloEntry' in profile:
                profile.pop('soloEntry')
                self.publish(profile)
        else:
            profile['soloEntry']={'portrait':blake2s(portrait.tobytes()).hexdigest(),'at':time.monotonic()}
            self.publish(profile)

    def observe(self, frame):
        hud = frame.info.setdefault("hud", {})
        hud["combatProfile"] = True
        hud['combatSession']=self.session
        party = gauges(frame)
        if not party and hud.get("map") and not hud.get("log"):
            if not self.saw_field:
                self.share_solo_entry(None)
            self.saw_field = True
            self.solo_portrait = None
            species = field_species(frame)
            if species:
                self.unrecognized_field_frames = 0
                self.remember(species)
                hud["playerSpecies"] = species
                hud["identityEvidence"] = "field portrait"
            else:
                self.unrecognized_field_frames += 1
                if self.unrecognized_field_frames == 3:
                    self.remember(None)
            return
        self.unrecognized_field_frames = 0
        allies = [face for side, face, _ in party if side == "green"]
        if party and self.saw_field:
            self.saw_field = False
            self.solo_portrait = allies[0] if len(allies)==1 else None
            self.share_solo_entry(self.solo_portrait)
        saved=self.saved()
        if len(allies)>1:
            self.solo_portrait = None
            if 'soloEntry' in saved:
                self.share_solo_entry(None)
        if len(allies)==1 and self.solo_portrait is None:
            entry=saved.get('soloEntry')
            if (isinstance(entry,dict) and isinstance(entry.get('at'),(float,int))
                    and 0<=time.monotonic()-entry['at']<=20
                    and entry.get('portrait')==blake2s(allies[0].tobytes()).hexdigest()):
                self.solo_portrait=allies[0]
        if (len(allies)==1 and self.solo_portrait is not None
                and np.mean(allies[0]!=self.solo_portrait)<.12):
            hud['playerPartyIndex']=0
            hud['soloSinceEntry']=True
            hud['identityEvidence']='sole battler since field entry'
        species = saved.get('species',self.species)
        slots = matching_party_slots(species, allies)
        # Attaching during an existing battle can skip field entry. The
        # player portrait is still visible between countdowns. Require a
        # unique green portrait match before binding a mid-battle identity.
        if allies and not slots and not species:
            candidate=field_species(frame)
            matching=matching_party_slots(candidate,allies)
            if len(matching)==1:
                species,slots=candidate,matching
                self.remember(species)
        if len(slots) != 1 and hud.get("turnRole") == "me" and len(allies) == 1:
            possible = [name for name in (*ROSTER, *STARTER_SIGNATURES) if matching_party_slots(name, allies)]
            if species is None and len(possible) == 1:
                species, slots = possible[0], [0]
        if len(slots) == 1:
            hud["playerSpecies"] = species
            hud["playerPartyIndex"] = slots[0]
            hud["identityEvidence"] = "verified green roster portrait"
