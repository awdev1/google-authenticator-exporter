
import argparse
import base64
import os
import re
import sys
import urllib.parse

from PIL import Image
from pyzbar.pyzbar import decode as zbar_decode

MIGRATION_PREFIX = "otpauth-migration://"

ALGORITHMS = {1: "SHA1", 2: "SHA256", 3: "SHA512", 4: "MD5"}
DIGITS = {1: 6, 2: 8}
TYPES = {1: "hotp", 2: "totp"}


def read_varint(buf, i):
    value = 0
    shift = 0
    while True:
        byte = buf[i]
        i += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, i


def parse_message(buf):
    fields = []
    i = 0
    while i < len(buf):
        key, i = read_varint(buf, i)
        field, wire = key >> 3, key & 0x7
        if wire == 0:
            value, i = read_varint(buf, i)
        elif wire == 2:
            length, i = read_varint(buf, i)
            value = buf[i:i + length]
            i += length
        else:
            raise ValueError(f"unsupported protobuf wire type {wire}")
        fields.append((field, value))
    return fields


def parse_migration_url(url):
    query = urllib.parse.urlparse(url).query
    data_b64 = urllib.parse.parse_qs(query).get("data", [None])[0]
    if not data_b64:
        raise ValueError("no data= parameter in migration URL")
    payload = base64.b64decode(urllib.parse.unquote(data_b64))

    accounts = []
    for field, value in parse_message(payload):
        if field != 1:
            continue
        acct = {"secret": b"", "name": "", "issuer": "",
                "algorithm": 1, "digits": 1, "type": 2, "counter": 0}
        for f, v in parse_message(value):
            if f == 1:
                acct["secret"] = v
            elif f == 2:
                acct["name"] = v.decode("utf-8", errors="replace")
            elif f == 3:
                acct["issuer"] = v.decode("utf-8", errors="replace")
            elif f == 4:
                acct["algorithm"] = v
            elif f == 5:
                acct["digits"] = v
            elif f == 6:
                acct["type"] = v
            elif f == 7:
                acct["counter"] = v
        accounts.append(acct)
    return accounts


def migration_batch_info(url):
    query = urllib.parse.urlparse(url).query
    data_b64 = urllib.parse.parse_qs(query).get("data", [None])[0]
    if not data_b64:
        return 1, 0
    payload = base64.b64decode(urllib.parse.unquote(data_b64))
    size, index = 1, 0
    for field, value in parse_message(payload):
        if field == 3 and isinstance(value, int):
            size = max(value, 1)
        elif field == 4 and isinstance(value, int):
            index = value
    return size, index


def decode_frame(cv2, detector, gray):
    results = []
    for code in zbar_decode(gray):
        results.append((code.data.decode("utf-8", errors="replace"), code.rect))
    if results:
        return results

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    boosted = clahe.apply(gray)
    for code in zbar_decode(boosted):
        results.append((code.data.decode("utf-8", errors="replace"), code.rect))
    if results:
        return results

    try:
        data, points, _ = detector.detectAndDecode(gray)
    except cv2.error:
        return results
    if data and points is not None:
        pts = points.reshape(-1, 2).astype(int)
        x, y = pts.min(axis=0)
        x2, y2 = pts.max(axis=0)
        results.append((data, (int(x), int(y), int(x2 - x), int(y2 - y))))
    return results


def open_camera(cv2, camera_index):
    cap = cv2.VideoCapture(camera_index, cv2.CAP_V4L2) if sys.platform.startswith("linux") \
        else cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        sys.exit(f"could not open camera {camera_index}")
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    cap.set(cv2.CAP_PROP_AUTOFOCUS, 1)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"camera {camera_index} opened at {w}x{h}")
    return cap


def scan_webcam(camera_index):
    import cv2

    cap = open_camera(cv2, camera_index)
    detector = cv2.QRCodeDetector()
    cv2.namedWindow("Scan Google export QR (q to finish)", cv2.WINDOW_NORMAL)

    window = "Scan Google export QR (q to finish)"
    found = {}
    batch_size = None
    warned_other = False
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print("warning: failed to read frame from camera", file=sys.stderr)
                break
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            for data, rect in decode_frame(cv2, detector, gray):
                if not data.startswith(MIGRATION_PREFIX):
                    if not warned_other:
                        print("ignored a QR that is not a Google export code")
                        warned_other = True
                    continue
                try:
                    size, index = migration_batch_info(data)
                except (ValueError, IndexError):
                    continue
                batch_size = size
                if index not in found:
                    found[index] = data
                    print(f"captured QR {index + 1} of {size}")
                x, y, w, h = rect
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 200, 0), 3)

            total = batch_size or "?"
            status = f"captured {len(found)} of {total}   q = finish"
            cv2.putText(frame, status, (10, 30), cv2.FONT_HERSHEY_SIMPLEX,
                        0.8, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(frame, status, (10, 30), cv2.FONT_HERSHEY_SIMPLEX,
                        0.8, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.imshow(window, frame)

            if batch_size and len(found) >= batch_size:
                print("all QR codes captured")
                break
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()

    if batch_size and len(found) < batch_size:
        missing = [str(i + 1) for i in range(batch_size) if i not in found]
        print(f"warning: missing QR code(s) {', '.join(missing)} of {batch_size}",
              file=sys.stderr)
    if not found:
        print("no Google export QR was read from the camera. Try more light, "
              "less glare, a steadier hold, or the phone closer to the lens.",
              file=sys.stderr)
    return [found[i] for i in sorted(found)]


def to_otpauth(acct):
    secret = base64.b32encode(acct["secret"]).decode().rstrip("=")
    kind = TYPES.get(acct["type"], "totp")
    label = acct["name"]
    if acct["issuer"]:
        label = f"{acct['issuer']}:{acct['name']}"
    params = {
        "secret": secret,
        "algorithm": ALGORITHMS.get(acct["algorithm"], "SHA1"),
        "digits": DIGITS.get(acct["digits"], 6),
    }
    if acct["issuer"]:
        params["issuer"] = acct["issuer"]
    if kind == "hotp":
        params["counter"] = acct["counter"]
    else:
        params["period"] = 30
    return f"otpauth://{kind}/{urllib.parse.quote(label)}?{urllib.parse.urlencode(params)}"


def scan_images(paths):
    urls = []
    for path in paths:
        codes = zbar_decode(Image.open(path))
        found = [c.data.decode("utf-8", errors="replace") for c in codes
                 if c.data.decode("utf-8", errors="replace").startswith(MIGRATION_PREFIX)]
        if not found:
            print(f"warning: no Google migration QR found in {path}", file=sys.stderr)
        urls.extend(found)
    return urls


def main():
    ap = argparse.ArgumentParser(
        description="Decode Google Authenticator export QR codes into otpauth:// URIs.")
    ap.add_argument("images", nargs="*", help="screenshot(s) of the export QR code(s)")
    ap.add_argument("--webcam", action="store_true",
                    help="scan the export QR code(s) live from a webcam")
    ap.add_argument("--camera", type=int, default=0,
                    help="camera index for --webcam (default: 0)")
    ap.add_argument("-o", "--output", default="otpauth_uris.txt",
                    help="output file (default: otpauth_uris.txt)")
    ap.add_argument("--qr-dir", default="otpauth_qr",
                    help="folder for one QR PNG per account (default: otpauth_qr; "
                         "use an empty string to skip)")
    args = ap.parse_args()

    if not args.images and not args.webcam:
        ap.error("pass image file(s) or --webcam")

    urls = scan_images(args.images)
    if args.webcam:
        urls.extend(scan_webcam(args.camera))
    if not urls:
        sys.exit("no migration QR codes decoded")

    seen = set()
    accounts = []
    for url in urls:
        for acct in parse_migration_url(url):
            if not acct["secret"]:
                continue
            key = (acct["secret"], acct["name"], acct["issuer"])
            if key in seen:
                continue
            seen.add(key)
            accounts.append(acct)

    uris = [to_otpauth(a) for a in accounts]

    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(uris) + "\n")

    print(f"wrote {len(uris)} account(s) to {args.output} (permissions 600)")

    if args.qr_dir:
        write_qr_codes(uris, accounts, args.qr_dir)

    print("Import these into your new app, then delete the output files.")


def write_qr_codes(uris, accounts, qr_dir):
    import qrcode

    os.makedirs(qr_dir, mode=0o700, exist_ok=True)
    for n, (uri, acct) in enumerate(zip(uris, accounts), start=1):
        label = acct["issuer"] or acct["name"] or "account"
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_") or "account"
        path = os.path.join(qr_dir, f"{n:02d}_{safe}.png")
        img = qrcode.make(uri)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            img.save(f)
    print(f"wrote {len(uris)} QR code(s) to {qr_dir}/ (permissions 600)")


if __name__ == "__main__":
    main()