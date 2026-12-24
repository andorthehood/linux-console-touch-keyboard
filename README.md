# Linux Console Touch Keyboard

`touchkbd` is an on-screen keyboard for Linux text consoles on devices
with imprecise touchscreens. Hold a key to preview it, slide to correct
your choice, then lift to type. Likely letters get larger touch targets
while the labels stay in place.

![The live touch map after typing git st, with a preview of the letter a](docs/keyboard.png)

After `git st`, the target for A extends into the edge of Ctrl. The
center of Ctrl still works for shortcuts. The outlines show the actual
touch boundaries, and brighter shading marks likely letters.

The keyboard draws directly on the framebuffer and can start at the
login prompt. It needs no physical buttons, desktop or network connection
while typing. Prediction and touch calibration run locally.

## Requirements

- A Linux virtual console, systemd, Python 3.11 or newer, and kernel
  support for evdev, uinput and the framebuffer console.
- A little-endian, packed true-color `/dev/fb0` using XRGB8888 or RGB565.
  The renderer reads the visible resolution, row stride and offsets.
  It scales a 640 × 208 layout to the screen width, using at most half
  of the display height. Small panels may make the labels hard to read.
- A touchscreen reporting X/Y and touch contact, or a type-B multitouch
  device with slots and tracking IDs. Only one contact is used. Automatic
  detection looks for a single direct touchscreen. If several match, set
  the device explicitly.
- A US keyboard layout for the printed legends to match the console
  keymap. The default style reads the Linux console font.

## Try it

Run these commands as a regular user. The example uses Debian packages.

```sh
sudo apt install git python3
git clone https://github.com/andorthehood/linux-console-touch-keyboard.git
cd linux-console-touch-keyboard
./touchkbd check
./touchkbd check-config
```

`check` runs the hardware-free tests. Five optional model checks skip
until you build the predictor. `check-config` shows the selected input
devices and the number of button bindings. Zero bindings is normal.

For better next-letter predictions, build the optional model components
on the target device.

```sh
sudo apt install gcc libc6-dev curl ca-certificates
./build-model
./touchkbd check
```

The build compiles a small C library for the bundled neural network,
downloads two public word-frequency lists, verifies their checksums and
creates a local word index. If you have the lists already, run
`./build-model /path/to/count-files`. The built-in predictor works
without these components. See [training and benchmarks](train/README.md).

From the active local text console, run `./touchkbd`. The launcher uses
sudo to start the keyboard with access to the console and devices.
Review the code first and keep the checkout under your control.
Use `./touchkbd status` to see the running keyboard and `./touchkbd stop`
to close it. A manually started keyboard stops when its login session ends.

## Typing on an imprecise screen

| Gesture | Result |
| --- | --- |
| Touch and hold | Preview the selected key above your finger, or below it on the top row |
| Slide a little left or right | Correct an adjacent letter before reaching its far edge |
| Lift on a key | Enter the selected key once |
| Slide up into the console and lift | Cancel without typing |
| Tap Shift, Ctrl or Alt | Apply the modifier to the next key |
| Swipe left across Space | Switch between the live touch map and a fixed grid |
| Swipe right across Space | Toggle prediction and touch calibration |

For a Space gesture, keep the full stroke inside Space and travel at
least a third of its width. A short movement still types a space.
Switching between the map and grid only changes the display. Turning
prediction off restores fixed targets and clears the context and calibration.

The default style is green. Try `./touchkbd --tui amber`, `--tui cyan` or
`--tui mono` for another palette. Use `./touchkbd --offline` for colored
keycaps with a built-in font. Stop the current keyboard before changing
styles. All styles work offline.

### Privacy and passwords

**Key previews remain visible, including when you type a password.**
At login and in standard password prompts with echo disabled, the keyboard
skips prediction and calibration. Full-screen programs can read secrets in
raw mode. Swipe right across Space to disable prediction before entering
a secret in those programs. The grid shows **OFF** when disabled.

The keyboard uses up to 48 characters of its own input in memory. Enter,
cursor movement, Ctrl or Alt shortcuts, ten seconds of inactivity and
hiding the keyboard clear the context. Steady taps adjust the touch
boundaries by up to five logical pixels. The keyboard saves neither
typed text nor calibration data. It does not inspect shell history or the
contents of the console.

## Configure a touchscreen or buttons

The defaults work without a configuration file. List input devices with
`./touchkbd devices`. To override the defaults, start with
[`touchkbd.example.toml`](touchkbd.example.toml).

```sh
test -e /etc/touchkbd.toml || sudo install -m 644 touchkbd.example.toml /etc/touchkbd.toml
sudoedit /etc/touchkbd.toml
./touchkbd check-config
```

For `[touch]`, set `device` to `"auto"`, an exact input device name, or
an event path under `/dev/input`. Stable paths under `by-id` or `by-path`
survive event number changes. Set `swap_xy`, `invert_x` or `invert_y`
to `true` for rotated or mirrored touch axes. Swapping happens first.
The driver’s reported coordinate ranges are scaled to the display.

### Optional hardware bindings

A separate input device can send keys or control the keyboard. For example,
these settings bind two buttons to visibility and redraw, use both together
to stop the keyboard, and map a third button to Enter. Replace the sample
device and codes with your own.

```toml
[buttons]
device = "Auxiliary Buttons"

[buttons.bindings]
"256" = "toggle"
"257" = "redraw"
"256+257" = "stop"
"258" = 28
```

Use Linux `EV_KEY` numbers as the quoted source keys. You can find them
with `evtest` on the intended button device. Integer targets are virtual
keycodes. Quoted targets are actions. Buttons in a chord defer their
single action until release. Other key bindings can repeat while held.
The keyboard listens without grabbing the device, so choose buttons
that do not already trigger unwanted system actions.

| Action | Effect |
| --- | --- |
| `toggle` | Hide or show the keyboard and resize the console |
| `redraw` | Refresh the keyboard after a screen clear |
| `toggle-map` | Show or hide adaptive boundaries |
| `toggle-prediction` | Turn prediction and calibration off or on |
| `previous-palette`, `next-palette` | Cycle the console-font palettes |
| `stop` | End the keyboard session, or reset and show it at login |

Restart the keyboard to apply changes. If a button device is unavailable
at runtime, touch input still works. If it disconnects while the keyboard
is hidden, the keyboard reopens.

## Start at login

First test touch input manually. Keep another way to log in available
during setup. Stop the manual keyboard and run the following from the
checkout.

```sh
./touchkbd stop
./install-login
sudo systemctl enable --now touchkbd-login@tty1.service
```

The installer copies the runtime and any built model files to
`/usr/local/lib/touchkbd`. It installs a systemd unit and generates
a device allowlist from your configuration. Review the input permissions
with `./touchkbd device-rules`. Where available, the installer uses stable
input symlinks. When switching devices, changing event numbers without
stable symlinks or updating the checkout, rerun `./install-login` and
`sudo systemctl restart touchkbd-login@tty1.service`.

Use `sudo journalctl -b -u touchkbd-login@tty1.service -n 15 --no-pager`
to diagnose startup problems. The temporary keyboard uses `touchkbd.service`.
The keyboard pauses while another virtual console or graphics mode is active.

### Uninstall the login service

```sh
sudo systemctl disable --now touchkbd-login@tty1.service
sudo rm /etc/systemd/system/touchkbd-login@.service.d/inputs.conf
sudo rmdir /etc/systemd/system/touchkbd-login@.service.d
sudo rm /etc/systemd/system/touchkbd-login@.service
sudo systemctl daemon-reload
```

You can then remove the installed copy in `/usr/local/lib/touchkbd` and,
if you created one, `/etc/touchkbd.toml`.
