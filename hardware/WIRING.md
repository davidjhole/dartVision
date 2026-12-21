# Wiring the electronics box

Everything runs from **one 24 V brick**: the LED ring, and (through the 24 V → 5 V converter) the
Raspberry Pi 4. The Pi switches the light through the MOSFET board on GPIO18, so the 180 flash and
dimming work, and the 4 cameras plug straight into the Pi. No ESP32 and no USB hub are needed.

It all lives in the printed box behind the board at 12 o'clock (`ebox.stl` + `ebox_lid.stl` in
`halo_v4/stl/`). The box sits flat on the back of the board, screwed through its floor, between the
two upper arms and above the stand's bracket. The Pi keeps its own heatsink and fan; the lid is a
honeycomb grille, so the fan draws cool air in from behind, and the warm air leaves through the slots
in the top wall.

> **Safety:** mains only ever goes into the brick, which sits outside the box. Everything inside is
> 24 V or 5 V. Do all the wiring with the brick **unplugged**, and do the checks in step 7 before
> the Pi is plugged in.

![Wiring diagram](wiring/wiring.png)

![The box from behind with the lid off](halo_v4/images/ebox_open.png)

*The box from behind with the lid off. The Pi is the normal way up (GPIO pins along the top) and its
USB and Ethernet ports poke out through the right wall, so the camera plugs sit outside the box, above
the upper arm and clear of the stand. The USB-C plug points down under the Pi. The MOSFET board is above
the Pi, the converter stands upright on the left and the Wago connectors are next to it. The 24 V
pigtail comes in through the notch in the bottom wall, between the two wrap posts.*

## Parts

| Part | Notes |
|---|---|
| Raspberry Pi 4 | with the heatsink + fan you already have on it (up to ~25 mm tall above the Pi's board) |
| 24 V brick | the one already powering the ring (2 A is enough, 3 A gives headroom) |
| 24 V → 5 V **5 A** converter | the sealed one (8–40 V in): red/black in, yellow/black out |
| MOSFET board (non-isolated) | terminals **+**, **LOAD**, **−** and **PWM**, **GND** |
| 5.5 × 2.1 mm **female** socket pigtail | from the YIXISI pack; the brick plugs into it outside the box |
| USB-C power lead (USB-C plug to 2 bare wires) | cut it to **15–20 cm**: shorter means less voltage drop |
| Wago 221 lever connectors (optional) | 1 × 5-way (221-415) for 24 V +, 1 × 3-way (221-413) for 24 V −, 2 × 2-way (221-412) for the 5 V side. Or skip them and join at the MOSFET's screw terminals (step 4) |
| 2 jumper wires, female one end | MOSFET PWM + GND to the Pi's pins. Bare-ended if the MOSFET has the green screw terminal |
| Red + black wire, 20–22 AWG, ~50 cm each | the 24 V links between the Wagos, the MOSFET and the converter |
| Optional: inline fuse holder + 3 A fuse | on the 24 V + right after the pigtail |
| **Box:** 4 × M3 heat-set inserts + 4 × M3 × 8 screws | lid |
| 4 × 4 × 16 mm countersunk wood screws | box floor to the back of the board |
| Small cable ties (2.5 mm) | the pigtail to its wrap posts, cable bundles |

## 1. Print

| File | Qty | Plate | Supports | Notes |
|---|---|---|---|---|
| `ebox.stl` | 1 | floor down (as saved) | none | 150 × 113 × 28.5 mm (31 mm with the lid on) |
| `ebox_lid.stl` | 1 | outer face down (as saved) | none | honeycomb, with the presser posts pointing up |

PLA, 0.2 mm layers, **3 walls**, 15 % gyroid. Then press **M3** heat-set inserts into the 4 corner posts.
Nothing else needs screws: the Pi, the converter and the MOSFET board sit on plain pillars and pins, and
posts under the lid press them down when the lid goes on.

## 2. Fix the box to the board

The box sits flat on the back of the board between the two upper arms, just above the hub, with its
open side to the back and the side with the big opening (for the Pi's ports) on the right as you look
from behind. Its bottom edge is 62 mm above the bull, so it clears the hub. Its sloping bottom corners
follow the upper arms.

1. Hold the empty box in place and mark the 4 countersunk holes in its floor.
2. Drill 2.5 mm pilot holes, no deeper than **12 mm** so you don't come out through the front of the board.
3. Drive the 4 × **4 × 16 mm** countersunk wood screws from inside the box. The board stays on the stand.

Do this before anything goes in the box: two of the screws sit under the Pi and one under the
converter.

## 3. Fit the parts

1. **USB-C lead into the Pi first:** its plug points down under the Pi, so fit it before the Pi goes in.
   There's only about **27 mm** between the edge of the Pi and the bottom wall. A straight plug that
   needs more (about 40 mm before the cable can bend) won't fit: use a **90° USB-C adapter** pointing
   right (as you look from behind), so the lead runs along under the Pi, or cut a notch in the bottom
   wall under the plug so it can poke out a little. Check it clears the hub: the top of the hub is only
   ~4 mm below the box.
2. **Pi:** with its heatsink and fan on, lower it in from the open side with the **USB ports going
   through the right wall** as you look in from behind (GPIO pins along the top), and drop its 4 corner
   holes over the pins. It just sits there until the lid presses it down. The micro-SD card is at the
   left end, so the Pi has to come out to change the card.
3. **Converter:** upright on the left, its slotted ears over the 2 pegs.
4. **MOSFET board:** above the Pi, green terminals on the left, stuck down with foam tape (see below).
5. **Wagos:** in the gap between the converter and the Pi: the 5-way at the bottom, the 3-way above it
   and the two 2-way ones at the top. A bit of foam tape under each stops them sliding about.
6. **24 V pigtail:** lay it into the notch at the left of the bottom wall (socket outside, where the brick
   plugs in). Wrap it round the 2 posts just inside in a figure 8, or cable-tie it to them, so a tug on
   the lead can't pull on the Wagos.

When it's all wired (step 4), the lid goes on with 4 × M3 × 8 screws. Its long tube posts land on the
Pi's 4 corners and the MOSFET board, and the 2 short round posts press on top of the converter. If one
of the Pi's corner posts lands on your heatsink or the fan wires, snip it off.

The MOSFET board's mounting holes are smaller than the 2 pins, so stick it down with foam tape instead.
Snip the pins off flush with their pads and stick the board on top of the pads.

## 4. Wire it

Strip ~11 mm for the Wagos (there's a strip gauge on the side), lift the lever, push the wire fully in,
close the lever. Tug each wire to check it.

| # | From | To | Wire |
|---|---|---|---|
| 1 | pigtail **red (+)** | Wago **24 V +** (5-way) (through the fuse if you fit one) | red |
| 2 | pigtail **black (−)** | Wago **24 V −** (3-way) | black |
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
| 13 | the Pi's fan **red** | Pi **pin 4** (5 V): most Pi fans use this; if yours is already plugged in, leave it | |
| 14 | the Pi's fan **black** | Pi **pin 6** (GND) | |
| 15 | 4 cameras | the Pi's 4 USB ports (any order) | |
| 16 | USB-C lead | Pi USB-C: **leave it unplugged until step 7** | |

That leaves one spare slot on the 24 V + Wago.

### No Wagos? Use the MOSFET's screw terminals

The MOSFET board's big **+** and **−** screw terminals can be the joining points instead (everything
together draws only ~1.3 A):

| MOSFET terminal | Wires in it |
|---|---|
| **+** | pigtail red, converter IN red, LED ring red (3 wires) |
| **−** | pigtail black, converter IN black |
| **LOAD** | LED ring black |
| **PWM**, **GND** | jumpers to Pi pins 12 and 14 |

Twist the bare ends that share a terminal together before you put them in, tighten well and tug each
one. If 3 won't fit in **+**, solder the converter's red to the pigtail red first (heatshrink) and put
that pair in. Without the 2-way Wagos, solder the converter's OUT yellow to the USB-C lead's red and OUT
black to its black, and heatshrink both (twisted + heatshrink works, but solder is better for the Pi).

- **The converter has two black wires** (in and out). Tape a label on each before you start. Inside the
  converter they're the same ground, but keep them where the table says.
- **Pin numbers** (Pi seen from behind, GPIO along the top, USB on the right): pin 1 is at the **left**
  end of the row further from the edge. **Every pin used here is in the row along the board edge**:
  counting from the left, 2, 4, 6, 8, 10, 12, 14. So pin 4 is the 2nd, pin 6 the 3rd, pin 12 the 6th and
  pin 14 the 7th.
- **PWM and GND on the MOSFET must both go to the Pi.** The GND jumper is what lets the Pi's signal
  switch the board.

## 5. Bring the cables in

The camera plugs go straight into the Pi's ports on the outside of the right wall (as you look from
behind), so they sit above the upper arm on that side, clear of the hub, bracket and pole.

- **The 2 cameras on that side** come up their arms to the plugs.
- **The 2 cameras on the other side** come across the back of the board **over the top of the box**,
  then down the right-hand side to the plugs.
- **The LED ring wire** comes in through the small notch in the bottom wall, just right of the pigtail.
- **The 24 V pigtail** comes in through its own notch in the bottom wall, between the wrap posts.

The notches are open at the back edge, so the cables just lie in and the lid closes over them. Leave a
little slack at each plug and cable-tie the bundles to the back of the arms.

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
6. **Settings → Show log** after a few minutes: the temperature should sit well under 70 °C with the
   fan running and the lid on, and there should be no "too little power" warning. If there is one,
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
| Router lists the Pi but SSH and the page don't answer | look at the Pi's LEDs: red solid and green flickering = booted, give it a minute; no green = SD card (reseat it); red off/blinking = 5 V problem. A power-off reboot often clears a first hang |
| Pi is running but the ring stays off | `config.yaml` still has the old light setup: set `lights: type: gpio`, `pin: 18`, remove any `on_url`/`off_url`, then `systemctl --user restart dartvision` |
| Lid won't close over the Pi | the heatsink + fan is taller than 21 mm above the underside of the Pi's board: raise `eb_pi_tall` in the .scad (it's 21) and print again |

## Power budget

| Load | Power |
|---|---|
| LED ring (~1.65 m of 24 V COB strip) | ~15–20 W |
| Pi 4 working hard, + 4 cameras + fan | ~10 W, through the converter (~12 W at 24 V) |
| **Total** | **~30 W ≈ 1.3 A at 24 V**: 65 % of a 2 A brick, 45 % of a 3 A one |

The Pi 4 allows 1.2 A in total across its USB ports; 4 of these cameras take about 0.6 A.
