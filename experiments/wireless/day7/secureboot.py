"""시큐어부트 검증 — 실제 서명을 만들고 변조 7종을 실제로 검증기에 넣어 본다.

무선 FW QA #7.

  이미지  512 KiB (헤더 + 페이로드)
  헤더    magic, version, svn, device_id, payload_len, payload_sha256
  서명    ① ECDSA P-256 / SHA-256  ② RSA-2048 PKCS#1 v1.5 / SHA-256
  정책
    P1  해시만
    P2  해시 + 서명(ECDSA)
    P3  P2 + 기기 바인딩(device_id)
    P4  P3 + 안티롤백(svn >= 퓨즈 값)

  공격 7종을 각 정책에 실제로 통과시켜 수용/거부를 센다.
  시간은 512 KiB 이미지에서 해시·서명 검증을 반복 측정한 값이다(플래시 읽기 제외).

실행:
    python3 experiments/wireless/day7/secureboot.py
    python3 experiments/wireless/day7/secureboot.py --json secureboot.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import struct
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa


def _default_out() -> Path:
    """리포 안에서 돌면 <repo>/reports/wireless-day7, 작업 폴더에서 돌면 이 스크립트 옆 reports."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p / "reports" / "wireless-day7"
    return here.parent / "reports"


OUT = Path(os.environ.get("WIRELESS_DAY7_OUT", _default_out()))
REP = OUT

IMG_KIB = 512
FUSE_SVN = 2
DEVICE = "dev-A"
MAGIC = b"FWQA"
HDR = struct.Struct(">4sHH16sI32s")  # magic, version, svn, device, len, sha256


def make_payload(seed: int, n: int) -> bytes:
    h = hashlib.sha256(str(seed).encode()).digest()
    out = bytearray()
    while len(out) < n:
        h = hashlib.sha256(h).digest()
        out += h
    return bytes(out[:n])


def make_image(payload: bytes, version: int, svn: int, device: str) -> bytes:
    dev = device.encode().ljust(16, b"\0")[:16]
    head = HDR.pack(
        MAGIC, version, svn, dev, len(payload), hashlib.sha256(payload).digest()
    )
    return head + payload


def parse(image: bytes):
    magic, version, svn, dev, plen, digest = HDR.unpack(image[: HDR.size])
    payload = image[HDR.size :]
    return {
        "magic": magic,
        "version": version,
        "svn": svn,
        "device": dev.rstrip(b"\0").decode(),
        "len": plen,
        "digest": digest,
        "payload": payload,
    }


def verify(
    image: bytes,
    sig: bytes,
    dev_ec,
    dev_rsa,
    policy: str,
    device=DEVICE,
    fuse=FUSE_SVN,
    algo="ecdsa",
) -> tuple[bool, str]:
    """부트로더 검증기. (통과 여부, 거부 사유)"""
    try:
        m = parse(image)
    except struct.error:
        return False, "헤더 파손"
    if m["magic"] != MAGIC:
        return False, "매직 불일치"
    if m["len"] != len(m["payload"]):
        return False, "길이 불일치"
    if hashlib.sha256(m["payload"]).digest() != m["digest"]:
        return False, "해시 불일치"  # P1 에서도 잡힌다
    if policy == "P1":
        return True, ""
    try:
        if algo == "ecdsa":  # 서명은 헤더까지 포함한 전체 이미지에 대한 것
            dev_ec.public_key().verify(
                sig, image[: HDR.size] + m["payload"], ec.ECDSA(hashes.SHA256())
            )
        else:
            dev_rsa.public_key().verify(
                sig,
                image[: HDR.size] + m["payload"],
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
    except InvalidSignature:
        return False, "서명 불일치"
    if policy == "P2":
        return True, ""
    if m["device"] != device:
        return False, "기기 불일치"
    if policy == "P3":
        return True, ""
    if m["svn"] < fuse:
        return False, "다운그레이드"
    return True, ""


def sign(image: bytes, key, algo="ecdsa") -> bytes:
    if algo == "ecdsa":
        return key.sign(image, ec.ECDSA(hashes.SHA256()))
    return key.sign(image, padding.PKCS1v15(), hashes.SHA256())


def attacks(
    good: bytes, good_sig: bytes, other_img: bytes, old_img: bytes, old_sig: bytes
) -> dict[str, tuple[bytes, bytes]]:
    """공격별 (이미지, 서명). 서명 키는 정상 키 그대로 쓴 것이 핵심이다."""
    p = parse(good)
    out: dict[str, tuple[bytes, bytes]] = {}

    # 1. 페이로드 1바이트 변조 (재서명 없음)
    pay = bytearray(p["payload"])
    pay[len(pay) // 3] ^= 0x01
    out["payload_flip"] = (good[: HDR.size] + bytes(pay), good_sig)

    # 2. 헤더 버전 필드 변조 (2 → 3)
    head = bytearray(good[: HDR.size])
    struct.pack_into(">H", head, 6, 3)
    out["header_version"] = (bytes(head) + p["payload"], good_sig)

    # 3. 끝 4 KiB 잘라내기 (전송 중 절단)
    out["truncate"] = (good[:-4096], good_sig)

    # 4. 서명 1비트 변조
    sig = bytearray(good_sig)
    sig[10] ^= 0x80
    out["sig_bitflip"] = (good, bytes(sig))

    # 5. 다른 기기용으로 서명된 정상 이미지 (같은 키)
    out["cross_device"] = (other_img, sign(other_img, KEYS["ec"]))

    # 6. 다운그레이드: 예전 버전(svn 1)에 유효한 서명
    out["downgrade"] = (old_img, old_sig)

    # 7. 해시 재계산: 변조 후 헤더의 해시를 공격자가 다시 채움 (서명은 그대로)
    pay2 = bytearray(p["payload"])
    for i in range(0, len(pay2), 4096):
        pay2[i] ^= 0xFF
    head2 = bytearray(good[: HDR.size])
    head2[HDR.size - 32 :] = hashlib.sha256(bytes(pay2)).digest()
    out["rehash"] = (bytes(head2) + bytes(pay2), good_sig)
    return out


def time_ops(n: int = 300, image: bytes = b"") -> dict:
    img = image
    ecdsa_sig = sign(img, KEYS["ec"])
    rsa_sig = sign(img, KEYS["rsa"], "rsa")

    def bench(fn) -> dict:
        samples = []
        for _ in range(n):
            t0 = time.perf_counter()
            fn()
            samples.append((time.perf_counter() - t0) * 1000.0)
        return {
            "mean_ms": statistics.fmean(samples),
            "p95_ms": statistics.quantiles(samples, n=20)[18],
            "min_ms": min(samples),
            "max_ms": max(samples),
        }

    ec_pub = KEYS["ec"].public_key()
    rsa_pub = KEYS["rsa"].public_key()
    body = img[: HDR.size] + parse(img)["payload"]
    return {
        "n": n,
        "image_kib": len(img) // 1024,
        "sha256": bench(lambda: hashlib.sha256(parse(img)["payload"]).digest()),
        "ecdsa_verify": bench(
            lambda: ec_pub.verify(ecdsa_sig, body, ec.ECDSA(hashes.SHA256()))
        ),
        "rsa2048_verify": bench(
            lambda: rsa_pub.verify(rsa_sig, body, padding.PKCS1v15(), hashes.SHA256())
        ),
        "full_chain_p4": bench(
            lambda: verify(img, ecdsa_sig, KEYS["ec"], KEYS["rsa"], "P4")
        ),
        "sign_ecdsa": bench(
            lambda: sign(img, KEYS["ec"]),
        )
        if False
        else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="reports/secureboot.json")
    args = ap.parse_args()

    global KEYS
    KEYS = {
        "ec": ec.generate_private_key(ec.SECP256R1()),
        "rsa": rsa.generate_private_key(public_exponent=65537, key_size=2048),
    }

    payload = make_payload(1, IMG_KIB * 1024)
    good = make_image(payload, version=2, svn=2, device=DEVICE)
    good_sig = sign(good, KEYS["ec"])
    other = make_image(payload, version=2, svn=2, device="dev-B")
    old = make_image(make_payload(2, IMG_KIB * 1024), version=1, svn=1, device=DEVICE)
    old_sig = sign(old, KEYS["ec"])

    policies = ["P1", "P2", "P3", "P4"]
    names = {"P1": "해시만", "P2": "+서명", "P3": "+기기 바인딩", "P4": "+안티롤백"}
    attacks_ = attacks(good, good_sig, other, old, old_sig)

    print("$ python3 experiments/wireless/day7/secureboot.py")
    print(
        f"이미지 {IMG_KIB} KiB · ECDSA P-256 / RSA-2048 · 퓨즈 SVN {FUSE_SVN} · 기기 {DEVICE}"
    )
    print()

    rows = {}
    for pol in policies:
        ok, why = verify(good, good_sig, KEYS["ec"], KEYS["rsa"], pol)
        assert ok, (pol, why)
        rows[pol] = {}
        for name, (img, sig) in attacks_.items():
            ok, why = verify(img, sig, KEYS["ec"], KEYS["rsa"], pol)
            rows[pol][name] = {"accepted": ok, "reason": why}
    labels = {
        "payload_flip": "페이로드 1바이트 변조",
        "header_version": "헤더 버전 변조",
        "truncate": "끝 4 KiB 절단",
        "sig_bitflip": "서명 1비트 변조",
        "cross_device": "다른 기기용 이미지",
        "downgrade": "구버전 서명 이미지",
        "rehash": "해시 재계산",
    }
    print("[1] 변조·공격 7종 × 검증 정책 4종 (O = 통과시킴, X = 거부)")
    head = "     " + "".join(f"{lab:>10s}" for lab in names.values())
    print(f"     {'공격':<22s}{'P1':>6s}{'P2':>6s}{'P3':>6s}{'P4':>6s}")
    for name in attacks_:
        line = f"     {labels[name]:<22s}"
        for pol in policies:
            line += "     X" if not rows[pol][name]["accepted"] else "     O"
        print(line)
    print()

    accepted = {
        pol: sum(1 for v in rows[pol].values() if v["accepted"]) for pol in policies
    }
    print(
        f"     통과시킨 공격 수  P1 {accepted['P1']}/7 · P2 {accepted['P2']}/7 · "
        f"P3 {accepted['P3']}/7 · P4 {accepted['P4']}/7"
    )
    print()

    t = time_ops(image=good)
    print("[2] 검증 비용 — 512 KiB 이미지, 300회 반복")
    for key, label in (
        ("sha256", "SHA-256(512 KiB)"),
        ("ecdsa_verify", "ECDSA P-256 검증"),
        ("rsa2048_verify", "RSA-2048 검증"),
        ("full_chain_p4", "P4 전체 체인"),
    ):
        v = t[key]
        print(
            f"     {label:<20s} 평균 {v['mean_ms']:6.3f} ms · p95 {v['p95_ms']:6.3f} ms "
            f"· 최대 {v['max_ms']:6.3f} ms"
        )
    print()

    report = {
        "params": {
            "image_kib": IMG_KIB,
            "fuse_svn": FUSE_SVN,
            "device": DEVICE,
            "policies": names,
            "labels": labels,
        },
        "baseline": {
            pol: verify(good, good_sig, KEYS["ec"], KEYS["rsa"], pol)[0]
            for pol in policies
        },
        "matrix": rows,
        "accepted": accepted,
        "timing": t,
        "key_der": {
            "ecdsa_pub_pem_len": len(
                KEYS["ec"]
                .public_key()
                .public_bytes(
                    serialization.Encoding.PEM,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            )
        },
    }
    if args.json:
        REP.mkdir(parents=True, exist_ok=True)
        (OUT / args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1))
        print("saved", args.json)


if __name__ == "__main__":
    main()
