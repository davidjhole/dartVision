# Wiring the electronics box

Everything runs from **one 24 V brick**: the LED ring, and (through the 24 V → 5 V converter) the
Raspberry Pi 4. The Pi switches the light through the MOSFET board on GPIO18, so the 180 flash and
dimming work, and the 4 cameras plug straight into the Pi. No ESP32 and no USB hub are needed.

It all lives in the printed box behind the board at 12 o'clock (`ebox.stl` + `ebox_lid.stl` in
`halo_v4/stl/`), with a small fan in the lid to keep the Pi cool.

> **Safety:** mains only ever goes into the brick, which sits outside the box. Everything inside is
> 24 V or 5 V. Do all the wiring with the brick **unplugged**, and do the checks in step 7 before
> the Pi is plugged in.

![Wiring diagram](wiring/wiring.png)

![The box from behind with the lid off](halo_v4/images/ebox_open.png)

*The box from behind with the lid off: Pi at the top (GPIO pins along the top, USB ports on the right),
the USB-C plug below it on the left, the MOSFET board in the middle, the converter on the right and the
Wago connectors at the bottom. The 24 V lead comes in through the hole in the left wall.*

## Parts

| Part | Notes |
|---|---|
| Raspberry Pi 4 | + a small stick-on heatsink on the processor (the big chip left of centre) |
| 30 × 30 × 10 mm **5 V** fan, 2 wires | e.g. a "Raspberry Pi 4 fan 30mm 5V"; these often come with heatsinks. It sits in the lid |
| 24 V brick | the one already powering the ring (2 A is enough, 3 A gives headroom) |
| 24 V → 5 V **5 A** converter | the sealed one (8–40 V in): red/black in, yellow/black out |
| MOSFET board (non-isolated) | terminals **+**, **LOAD**, **−** and **PWM**, **GND** |
| 5.5 × 2.1 mm **female** socket lead | from the YIXISI pack; the brick plugs into it. A panel-mount 5.5 × 2.1 socket also fits the 12 mm hole |
| USB-C power lead (USB-C plug to 2 bare wires) | cut it to **15–20 cm**: shorter means less voltage drop |
| Wago 221 lever connectors | 1 × 5-way (221-415) for 24 V +, 1 × 3-way (221-413) for 24 V −, 2 × 2-way (221-412) for the 5 V side |
| 2 jumper wires, female one end | MOSFET PWM + GND to the Pi's pins. Bare-ended if the MOSFET has the green screw terminal |
| Red + black wire, 20–22 AWG, ~50 cm each | the 24 V links between the Wagos, the MOSFET and the converter |
| Optional: inline fuse holder + 3 A fuse | on the 24 V + right after the socket lead |
| **Box:** 4 × M2.5 heat-set inserts + 4 × M2.5 × 6 screws | Pi |
| 4 × M3 heat-set inserts + 4 × M3 × 8 screws | lid |
| 4 × M3 × 16 screws + nuts (or the fan's own screws) | fan to the lid |
| 2 × 4 × 30 mm pan-head wood screws | box to the hub, through the hub into the back of the board |
| Small cable ties (2.5 mm), double-sided foam tape | converter, MOSFET board, cables |

## 1. Print

| File | Qty | Plate | Supports | Notes |
|---|---|---|---|---|
| `ebox.stl` | 1 | floor down (as saved) | none | 150 × 121 × 36 mm |
| `ebox_lid.stl` | 1 | outer face down (as saved) | none | fan grille over the Pi's processor |

PLA, 0.2 mm layers, **3 walls**, 15 % gyroid. Then press in the heat-set inserts: **M2.5** into the 4
Pi posts and **M3** into the 4 corner posts.

## 2. Fix the box to the stand

The box sits behind the board between the two upper arms, its floor against the hub, open side to the
back. The hub already has 2 holes for it, just above the middle.

1. Hold the empty box in place so its 2 round bosses (bottom middle, inside) line up with the hub's holes.
2. Drive the 2 × **4 × 30 mm** wood screws from inside the box, through the bosses and the hub, into
   the back of the board. The board stays on the stand.

Do this before anything goes in the box: the Wagos sit right over these screws.

## 3. Fit the parts

1. **Pi:** heatsink on the processor, then screw the Pi onto its 4 posts with M2.5 × 6, **USB ports on
   the right** as you look in from behind (GPIO pins along the top). The micro-SD card is at the
   left end, so the Pi has to come out to change the card.
2. **Converter:** lay it across the 2 ridges on the right of the floor and put a cable tie round it
   through each ridge's tunnel.
3. **MOSFET board:** foam tape, in the middle under the Pi, terminals facing you.
4. **24 V lead:** from inside, push the socket lead's bare end in through the hole in the left wall
   (socket outside, where the brick plugs in), and put a cable tie round the lead through the little
   ridge just inside the hole, so a tug on the lead can't pull on the Wago.
5. **Fan:** screw it to the inside of the lid with its **sticker facing into the box** (the sticker
   side is where the air comes out), so it blows cool air from behind onto the Pi. The warm air leaves
   through the slots in the top wall.

## 4. Wire it

Strip ~11 mm for the Wagos (there's a strip gauge on the side), lift the lever, push the wire fully in,
close the lever. Tug each wire to check it.

| # | From | To | Wire |
|---|---|---|---|
| 1 | socket lead **red (+)** | Wago **24 V +** (5-way) (through the fuse if you fit one) | red |
| 2 | socket lead **black (−)** | Wago **24 V −** (3-way) | black |
| 3 | Wago 24 V + | MOSFET **+** | red, 20–22 AWG |
| 4 | Wago 24 V − | MOSFET **−** | black, 20–22 AWG |
| 5 | Wago 24 V + | LED ring **+** (red wire from the ring) | |
| 6 | MOSFET **LOAD** | LED ring **−** (black wire from the ring) | |
| 7 | Wago 24 V + | converter **IN red** | |
| 8 | Wago 24 V − | converter **IN black** | |
| 9 | converter **OUT yellow (5 V)** | 2-way Wago | USB-C lead **red** |
| 10 | converter **OUT black** | 2-way Wago | USB-C lead **black** |
| 11 | MOSFET **PWM** | Pi **pin 12** (GPIO18) | jumper |
| 12 | MOSFET **GND** | Pi **pin 14** (GND) | jumper |
| 13 | fan **red** | Pi **pin 4** (5 V) | |
| 14 | fan **black** | Pi **pin 6** (GND) | |
| 15 | 4 cameras | the Pi's 4 USB ports (any order) | |
| 16 | USB-C lead | Pi USB-C: **leave it unplugged until step 7** | |

That leaves one spare slot on the 24 V + Wago.

- **The converter has two black wires** (in and out). Tape a label on each before you start. Inside the
  converter they're the same ground, but keep them where the table says.
- **Pin numbers** (Pi seen from behind, GPIO along the top, USB on the right): pin 1 is at the **left**
  end of the row further from the edge. **Every pin used here is in the row along the board edge**:
  counting from the left, 2, 4, 6, 8, 10, 12, 14. So pin 4 is the 2nd, pin 6 the 3rd, pin 12 the 6th and
  pin 14 the 7th.
- **PWM and GND on the MOSFET must both go to the Pi.** The GND jumper is what lets the Pi's signal
  switch the board.

## 5. Bring the cables in

The cable notches are open at the back edge, so the cables just lie in and the lid closes over them.

- **Cameras at 2 and 10 o'clock** come down their arms into the notches in the two sloping lower walls.
- **Cameras at 4 and 8 o'clock** come along their arms to the middle, up past the hub and in through the
  wide notch at the bottom.
- **LED wires** come in through the sloping-wall notch on the side they come down.
- The narrow notch in the top wall is a spare (HDMI or anything else later).

Leave a little slack at each plug and cable-tie the bundles to the back of the arms.

## 6. Software

On the Pi, in `config.yaml`:
```yaml
lights:
  type: gpio
  pin: 18          # the MOSFET's PWM wire, Pi pin 12
  brightness: 1.0  # normal level, 0.0 - 1.0
```
Keep `brightness: 1.0` while playing. Dimming works by switching the light on and off very fast,
which can show as dark bands in the camera pictures; full brightness has no flicker.

## 7. First power-up

1. **Before power, with a multimeter on continuity (beep):** there must be **no beep** between the
   24 V + and 24 V − Wagos, and none between the USB-C lead's red and black ends. A beep means a short:
   find it before going on.
2. **USB-C still unplugged:** plug in the brick. The ring stays **off** (nothing drives the MOSFET yet).
   Measure the USB-C lead's red to black: **4.9–5.25 V**. Anything else, unplug and check wires 7–10.
3. Unplug the brick, plug the USB-C lead into the Pi, plug the brick back in. The Pi boots, dartvision
   starts after about half a minute and the ring comes on.
4. On the phone page: **Settings → Set up cameras**. The cameras are remembered by the USB port they're
   in, so after moving them from the hub to the Pi they come up as new: tick all 4, turn each until the
   board is at the bottom, **Save**, then **Calibrate cameras** for all 4.
5. **Settings → Test 180 flash:** the ring should blink.
6. **Settings → Show log** after a few minutes: the temperature should now sit well under 70 °C (it was
   78–79 °C without cooling), and there should be no "too little power" warning. If there is one,
   shorten the USB-C lead or solder it straight to the converter's output.

## If something's wrong

| What you see | Check |
|---|---|
| Ring always on, even with the Pi off | strip − is on the MOSFET's **−** instead of **LOAD** |
| Ring never comes on | `lights: type: gpio` in config.yaml; PWM jumper on pin **12**; MOSFET GND jumper to pin 14 |
| Ring flickers or shows bands in the camera pictures | `brightness: 1.0` |
| Pi reboots or the log says "too little power" | the USB-C lead: shorter, or 20 AWG; check the 5 V reads 5.0 V or more |
| A camera shows NO PICTURE | reseat its USB plug; then **Set up cameras** again |
| Fan doesn't spin | red on pin **4**, black on pin **6** (both in the edge row) |

## Power budget

| Load | Power |
|---|---|
| LED ring (~1.65 m of 24 V COB strip) | ~15–20 W |
| Pi 4 working hard, + 4 cameras + fan | ~10 W, through the converter (~12 W at 24 V) |
| **Total** | **~30 W ≈ 1.3 A at 24 V**: 65 % of a 2 A brick, 45 % of a 3 A one |

The Pi 4 allows 1.2 A in total across its USB ports; 4 of these cameras take about 0.6 A.
