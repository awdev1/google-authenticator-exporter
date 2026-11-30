# Google Authenticator Exporter

Decode Google Authenticator "Transfer accounts" QR codes into standard `otpauth://` URIs, so you can move your 2FA accounts to apps like Aegis, 2FAS, Bitwarden, Ente Auth, or KeePassXC.

Scan the export QR live with a webcam, or pass screenshots. Multi-part exports (Google splits large exports across several QR codes) are merged automatically.

## Setup

Tested with Python 3.13.5.

Linux and macOS:

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell):

```
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

You also need the zbar library:

- Debian/Ubuntu: `sudo apt install libzbar0`
- macOS: `brew install zbar`
- Windows: nothing extra, zbar is bundled with `pyzbar`. If importing it fails with a missing DLL error, install the [Visual C++ Redistributable for Visual Studio 2013](https://www.microsoft.com/en-us/download/details.aspx?id=40784).

On Windows, use `py` instead of `python3` in the commands below.

## Usage

Scan from a webcam:

```
python3 main.py --webcam
```

1. In Google Authenticator, open Transfer accounts, then Export.
2. Hold the QR code up to the camera.
3. For multi-part exports, swipe to the next code. Scanning stops once every part is captured. Press `q` or Esc to finish early.

Use `--camera N` to pick a different camera.

Decode screenshots instead:

```
python3 main.py export1.png export2.png
```

## Output

- `otpauth_uris.txt`: one `otpauth://` URI per account (change with `-o`)
- `otpauth_qr/`: one QR code PNG per account, for apps that import by scanning (change with `--qr-dir`, or pass `--qr-dir ""` to skip)

Both are written with `600` permissions.

## Security

The output files contain your 2FA secrets. Import them into your new app, then delete them. They are listed in `.gitignore` so they are not committed by accident.
