# Trakanon: voice design

## Who is speaking

Trakanon was the Ring of Scale's poison dragon, the general who wanted to go to war on the Iksar while the council
waited. He did, and the empire of Sebilis fell. Now he lies in the drowned heart of Old Sebilis, still alive in
the way a corpse is still a body. His scales slough off, his lungs are wet, his poison has turned on him. He has
lost none of his power and all of his patience. Every mortal who reaches him is a thief.

So the voice is not "a big dragon". It is three things at once:

1. **An enormous instrument.** The words come out of a throat many times a man's length, through a chest the size of
   a hall. Size is heard as low formants and as resonance, not just low pitch.
2. **A ruined instrument.** That throat is rotting. Fluid sits in it; breath catches and bubbles; at the end of a
   phrase, when the air runs out, the rot is louder. He does not growl like a beast. He rattles like the dead.
3. **A poisoned one.** What leaves his mouth is venom. Every sibilant trails off as hiss; when he breathes on the
   raid, the hiss is the attack.

His manner is the opposite of his body: cold, slow, exact, contemptuous. He never rushes, so the voice never
does; the rot is what interrupts him, not emotion.

## The voice core (every line)

| Element | What it is | Why |
|---|---|---|
| Base | VoxCPM2 voice 3 (`candidates\cand_3.wav`): the lowest and steadiest of the three, about 104 Hz with a narrow range | Voices 1 and 2 swing their pitch theatrically; that is the "dude" |
| Throat | formants x0.80, pitch -3 st, pitch range x0.85, 8% slower | Longer vocal tract reads as size; a narrow range keeps him cold |
| Chest | a short resonance built from five low body modes (40-150 Hz) mixed under the voice, plus an octave-down layer on voiced sound | The voice should sound like it comes from inside something huge |
| Rot | an irregular, bubbling rattle (a jittered pulse train driving a saturated mid-band copy of the voice), rising toward the end of every phrase | Breath running out through a wet, ruined throat |
| Venom | every unvoiced consonant is extended by a trailing hiss; sibilants lifted | The poison is in his breath |
| Tone | chest shelf up, boxy mids down, presence kept for the words, the human "air" above 7 kHz cut | Takes the studio-human sheen off without losing consonants |

## Performance by situation

| Line | Situation | Performance | Room |
|---|---|---|---|
| lairAwakening | Stirring as a raid crosses into his lair | Very slow, savoring. A long wet intake before he speaks; rattle moderate; full venom on "Sebilis", "Iksar" | Lair, heard from across it: deep, dark, long |
| hailDismissal | Hailed by a mortal beneath his notice | Cold and unhurried; the least rot of any line (he is not exerting himself) | Lair, middle distance |
| willNotEvade | In melee, dragging a fleeing player back | Sudden and hard; growl drive up, rattle surges, no breath first | Face to face: drier, closer |
| poisonBark | Breathing poison over the raid | Spat out; then the venom itself: a long caustic hiss with the rattle in it | Face to face |
| furyRoar | The raid has broken through; he rears up | The one line where control breaks: wide pitch, everything driven, rattle at full | Lair, filled: the cavern answers him |
| rotLament | Alone in the dark between raids | Near a whisper; a breathy, whispered double under the voice; slow, wet bubbling instead of rattle | Lair, intimate: close but the tail is long |
| deathRattle | Brought down, the last breath | Failing breath, shaky intake, the rattle overtakes the voice at each phrase end and the line ends in a long wet exhale | Face to face, on the floor |

## The space

Old Sebilis is a sunken city: stone, water, a lair large enough for a dragon. The room is two impulse responses:
early reflections from a limestone cave (Creswell Crags) for the close stone, and the long tail of York Minster,
darkened and shortened to about 3.5 s, for the size. Both are OpenAIR recordings (University of York; attribution
required). The reverb waits 40-80 ms behind the voice and ducks under the words so the consonants stay in front.

## What success sounds like

Not a man with a low voice in a cave. Something vast and dying that still talks down to you, whose breath you would
not want to be near. Every word still understandable on first listen.
