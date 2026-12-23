"""One-off migration. Inspect archives as data, never execute a candidate."""
import hashlib
import json
import tarfile

from scripts import check_release_privacy as guard, image_inventory, review_oci
from scripts.check_release_privacy import check, digest, parse
from scripts.collect_sources import sha256

# Source package inventories and shipped application, runtime and license files
# from the two public 1.4.320-1 platforms. No dependency change is planned.
BASELINES = {
    "amd64": (
        "4b8fb0204376000ce8566d330bcc5d59050d31b21ee65330028847b1ad0e19a4",
        "ad21c8c9c8aa1ecc5a2568ed0e289b4e79b13dc799cb5517776e6da3dc1bd46f",
    ),
    "arm64": (
        "aa9f424e9c17f6dfb9edb74263508468cdc1facd24f64eec3ca87afb637a8683",
        "e80e8acf275f5b9c652f668e6065ccd370744aa2aa9c3a215e43b76d0493b981",
    ),
}
VERSION = "1.4.320-2"


def filesystem(archive, layers):
    records = []
    regular = {}
    for number, desc in enumerate(layers):
        name = "blobs/sha256/" + desc["digest"][7:]
        with archive.extractfile(name) as raw:
            check("sha256:" + hashlib.file_digest(raw, "sha256").hexdigest() == desc["digest"])
        with archive.extractfile(name) as raw, tarfile.open(fileobj=raw, mode="r|*") as layer:
            for entry in layer:
                path = entry.name.removeprefix("./")
                check(not path.startswith("/") and ".." not in path.split("/"))
                if not path.startswith(("opt/", "usr/local/", "usr/share/doc/", "usr/share/common-licenses/")) and path not in (
                        "run.sh", "install-orca.sh", "orca-checksums.json", "tmp/server-pins.json"):
                    continue
                if entry.isdir():
                    continue
                value = entry.linkname
                if entry.isreg():
                    with layer.extractfile(entry) as stream:
                        value = hashlib.file_digest(stream, "sha256").hexdigest()
                    regular["/" + path] = value
                records.append((number, path, entry.type.hex(), entry.mode, entry.uid, entry.gid, value))
    check(records and regular)
    return digest(json.dumps(sorted(records)).encode()), regular


def notices(inv, regular):
    check(inv["notices"] and inv["javascript"] and inv["debian"])
    check(regular["/usr/local/bin/ha"] == inv["ha_cli"])
    check(regular["/usr/local/bin/docker-entrypoint.sh"] == inv["entrypoint"])
    for filename, value in image_inventory.REVIEWED_NOTICES.items():
        check(regular["/usr/share/doc/orca-ade/" + filename] == value)
    for name, (version, expected) in image_inventory.REVIEWED_BUNDLES.items():
        bundle = inv["bundles"][name]
        check(bundle["version"] == version and bundle["sha256"] == expected)
        check(digest(json.dumps(bundle["files"], sort_keys=True).encode()) == expected)
        root = "/usr/local/lib/node_modules/corepack/" if name == "corepack" else "/opt/yarn-v" + version + "/"
        check(all(regular[root + path] == value for path, value in bundle["files"].items()))
    for component in inv["javascript"]:
        check(component["license"] and component["notices"])
        check(all(regular[path] == value for path, value in component["notices"].items()))


def inspect(root, review, commit):
    check(review["version"] == VERSION and review["commit"] == commit and review["sealed"] is True)
    source = root / "sources.tar"
    check(sha256(source) == review["sources_sha256"])
    guard.sources(source, commit, revalidate=True)
    stats = {}
    with tarfile.open(source, "r:") as tar:
        records = parse(guard.read(tar, tar.getmember("debian/sources.json")))
        for arch in ("amd64", "arm64"):
            info = review["images"][arch]
            path = root / (arch + ".tar")
            check(info["arch"] == arch and info["commit"] == commit and sha256(path) == info["archive_sha256"])
            guard.image(path, arch, commit)
            data = {}
            for name in ("image.json", "debian.tsv", "inventory.json", "sbom.spdx.json"):
                data[name] = guard.read(tar, tar.getmember("review-" + arch + "/" + name))
                if name != "image.json":
                    check(digest(data[name]) == info[name.split(".")[0] + "_sha256"])
            check(parse(data["image.json"]) == info)
            inv = parse(data["inventory.json"])
            with tarfile.open(path, "r:") as image:
                index, native, att, spdx, layers = review_oci.select_image(image, arch, info["config"])
                check((index, native, att) == (info["index"], info["image"], info["attestation"]))
                check(spdx == parse(data["sbom.spdx.json"]))
                check(json.loads(json.dumps(review_oci.check_coverage(inv, spdx))) == info["additional_packages"])
                history = review_oci.layer_packages(image, layers)
                check(sorted(history.union(inv["debian"])) == data["debian.tsv"].decode().splitlines())
                fingerprint, files = filesystem(image, layers)
                check((fingerprint, digest(("\n".join(sorted(history)) + "\n").encode())) == BASELINES[arch])
                notices(inv, files)
                stats[arch] = {"layers": len(layers), "spdx": len(spdx["packages"]),
                               "js": len(inv["javascript"]), "packages": len(history),
                               "sources": len(records), "manifest": native}
    return stats
