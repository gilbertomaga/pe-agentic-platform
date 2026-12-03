"""
The facts a bundle can be built from, and nothing else.

This module reads what the pipeline left behind. It does not run anything and it does not decide
anything, which is the point: a component that both produces the evidence and judges it is a
component that can be asked to judge gently. The steps that do the work write their own result,
and this reads those files back.

Three states, not two. A fact is held, not held, or not evidenced, and the third one is not a
polite version of the second. "We checked and it failed" and "we never checked" send an auditor
in different directions, and collapsing them into one red cross loses the difference exactly
where it matters.

`PRODUCES` is the full set of keys this module can ever return. The catalog is checked against it
when it loads, so a control mapped to evidence nobody emits is a startup error rather than a
control that quietly reads as unmet on every bundle until somebody looks.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

from supply import verify as supply
from trail import trail


@dataclass(frozen=True)
class Fact:
    #: True held, False not held, None not evidenced at all.
    held: bool | None
    detail: str
    #: The individual findings behind a `not held`, named so that each one can be carried
    #: deliberately rather than the whole control being waved through. See assurance/exceptions.py.
    findings: tuple[str, ...] = ()

    @property
    def state(self) -> str:
        return {True: "held", False: "not_held", None: "not_evidenced"}[self.held]


#: Every key this module can return. The catalog may not name anything outside it.
PRODUCES = (
    "trail.chain_intact",
    "trail.no_unnamed_approvals",
    "trail.run_recorded",
    "compliance.separation_of_duties",
    "tests.all_passed",
    "tests.containment_exercised",
    "quality.no_new_untested_code",
    "supply.image_pinned",
    "supply.image_signed",
    "supply.policy_engine_verified",
    "supply.bill_of_materials",
    "supply.bill_of_materials_signed",
    "security.no_committed_secrets",
    "security.static_analysis_clean",
    "security.image_free_of_fixable_vulnerabilities",
)


def _read(path: Path) -> dict | None:
    """A missing evidence file is not evidenced. A malformed one is a failure, loudly."""
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _tests(evidence: dict | None) -> dict[str, Fact]:
    if evidence is None:
        missing = Fact(None, "no tests.json in the evidence directory; the suite result was "
                             "never written, so this bundle cannot speak for it")
        return {"tests.all_passed": missing, "tests.containment_exercised": missing}

    failed = evidence.get("failed", 0) + evidence.get("errors", 0)
    passed = evidence.get("passed", 0)
    contained = bool(evidence.get("containment_exercised"))
    return {
        "tests.all_passed": Fact(
            failed == 0 and passed > 0,
            f"{passed} passed, {failed} failed, {evidence.get('skipped', 0)} skipped"),
        # A suite that skipped the containment tests is green and proves nothing about
        # containment. The count alone cannot tell you that, so the step that ran it says so.
        "tests.containment_exercised": Fact(
            contained,
            "the sandbox tests ran against a real daemon" if contained else
            "the sandbox tests were skipped, so this run proves nothing about containment"),
    }


def _quality(evidence: dict | None) -> dict[str, Fact]:
    if evidence is None:
        return {"quality.no_new_untested_code": Fact(
            None, "no quality.json in the evidence directory; the coverage gate did not run")}

    # Not comparable is not a pass. A partial run cannot say whether the change left more code
    # untested, so the bundle records that the question was unanswered rather than answered yes.
    if not evidence.get("comparable", True):
        return {"quality.no_new_untested_code": Fact(
            None, f"{len(evidence.get('tests_not_run', []))} tests did not run, so coverage "
                  "describes a partial execution and was not judged")}

    breaches = evidence.get("breaches") or []
    return {"quality.no_new_untested_code": Fact(
        bool(evidence.get("held")),
        f"{evidence.get('uncovered')} uncovered lines of {evidence.get('statements')}, "
        f"baseline {evidence.get('baseline')} recorded "
        f"{evidence.get('baseline_recorded_on', 'unknown')}" if not breaches else
        "; ".join(breaches[:3]))}


def _supply(evidence: dict | None) -> dict[str, Fact]:
    if evidence is None:
        missing = Fact(None, "no supply.json in the evidence directory")
        return {"supply.image_pinned": missing,
                "supply.image_signed": missing,
                "supply.policy_engine_verified": missing,
                "supply.bill_of_materials": missing,
                "supply.bill_of_materials_signed": missing}

    image = evidence.get("image", "")
    sbom = evidence.get("bill_of_materials") or {}
    return {
        "supply.image_pinned": Fact(
            "@sha256:" in image, image or "no image recorded"),
        # The image the platform produces, checked against the identity that may produce it.
        # Until 2026-12-03 this was a declared gap, because the platform ran an image somebody
        # else built and nothing signed it under a name. See D17.
        "supply.image_signed": Fact(
            evidence.get("image_signature_verified"),
            evidence.get("image_signature_detail") or "nothing checked a signature on the image"),
        "supply.policy_engine_verified": Fact(
            bool(evidence.get("policy_engine_verified")),
            evidence.get("policy_engine_detail")
            or ("opa matched its pinned checksum"
                if evidence.get("policy_engine_verified") else
                "the policy engine on this machine is not the binary that was pinned")),
        # Evidence, not a gate. It answers what was in the thing that ran, after the fact,
        # which is the question a disclosure makes urgent and nobody can answer in arrears.
        "supply.bill_of_materials": Fact(
            bool(sbom.get("sha256")),
            f"{sbom.get('format', 'unknown format')}, {sbom.get('components', '?')} components, "
            f"sha256 {sbom.get('sha256', 'none')}" if sbom else "no bill of materials"),
        # Verified rather than present. A signature nobody checks is a file, and the check has
        # to name whose signature it will accept or it accepts anybody's. See D16.
        "supply.bill_of_materials_signed": Fact(
            sbom.get("signature_verified"),
            sbom.get("signature_detail") or "nothing checked a signature on the bill of materials"),
    }


def _security(evidence: dict | None) -> dict[str, Fact]:
    if evidence is None:
        missing = Fact(None, "no security.json in the evidence directory; the scanners did not "
                             "run, which is not the same finding as a clean scan")
        return {"security.no_committed_secrets": missing,
                "security.static_analysis_clean": missing,
                "security.image_free_of_fixable_vulnerabilities": missing}

    secrets = evidence.get("secrets") or {}
    image = evidence.get("image_vulnerabilities") or {}
    static = evidence.get("static_analysis") or {}
    found = secrets.get("findings")
    fixable = image.get("fixable")

    return {
        # The detail names rules and paths and never a secret. An evidence bundle that carries
        # what the scanner found is a second copy of the leak, filed somewhere immutable.
        "security.no_committed_secrets": Fact(
            found == 0 if found is not None else None,
            f"{secrets.get('scanner', 'scanner')} found nothing in {secrets.get('scanned', '?')}"
            if found == 0 else
            f"{found} findings: {', '.join(secrets.get('rules', [])[:5])}"
            if found else "the secret scan did not report",
            # Deliberately none. A committed secret is not a thing to carry for a month, it is
            # a thing to rotate, so there is nothing here for an exception to match on.
            findings=()),
        # Above the threshold blocks; below it is counted and read once, which is not the same
        # thing. The two defects this found on its first run were both below it. See D18.
        "security.static_analysis_clean": Fact(
            static.get("above_threshold") == 0 if static.get("above_threshold") is not None
            else None,
            f"{static.get('scanner', 'scanner')} over {static.get('scanned', '?')}: "
            f"{static.get('above_threshold')} at or above {static.get('threshold', '?')}, "
            f"{static.get('below_threshold')} below it"
            if static.get("above_threshold") is not None else
            "nothing analysed this platform's own code",
            findings=tuple(static.get("above_threshold_ids") or ())),
        "security.image_free_of_fixable_vulnerabilities": Fact(
            fixable == 0 if fixable is not None else None,
            f"{image.get('scanner', 'scanner')} on {image.get('target', '?')}: "
            f"{fixable} fixable at {image.get('severities', 'HIGH,CRITICAL')}, "
            f"{image.get('unfixable', '?')} with no fix available"
            if fixable is not None else "the image scan did not report",
            findings=tuple(image.get("fixable_ids") or ())),
    }


def _trail(run_id: str, trail_path: Path) -> dict[str, Fact]:
    records = trail.find(run_id, trail_path)
    faults = trail.verify(trail_path)
    unnamed = [e for e in trail.unresolved(trail_path) if e["run_id"] == run_id]
    return {
        "trail.chain_intact": Fact(
            not faults,
            "chain and head anchor verify" if not faults else
            "; ".join(f"record {f.seq}: {f.why}" for f in faults)),
        "trail.no_unnamed_approvals": Fact(
            not unnamed,
            "no gated action proceeded without a named approver" if not unnamed else
            f"{len(unnamed)} gated actions went ahead with nobody named against them"),
        "trail.run_recorded": Fact(
            bool(records),
            f"{len(records)} records for this run" if records else
            f"nothing in the trail for run {run_id}, so there is nothing to assure"),
    }


def _compliance(run_id: str, trail_path: Path) -> dict[str, Fact]:
    """Read the separation back off the record, rather than trusting that the gate ran.

    The runtime refuses an action whose approver is its requester, so in the normal case this
    can only ever confirm. That is the point: a control is evidenced by the record it left, and
    a record written by an older runtime, or by any route that stopped going through the gate,
    fails here instead of being assumed clean.
    """
    gated = [e for e in trail.find(run_id, trail_path) if e.get("approver")]
    if not gated:
        return {"compliance.separation_of_duties": Fact(
            True, "no action in this run needed a human, so there was no separation to enforce")}

    breaches = []
    for entry in gated:
        asked = ((entry.get("evidence") or {}).get("requested_by") or "").strip().lower()
        approved = (entry.get("approver") or "").strip().lower()
        if not asked:
            breaches.append(f"record {entry['seq']}: approved by {approved}, nobody recorded "
                            "as having requested it")
        elif asked == approved:
            breaches.append(f"record {entry['seq']}: {approved} approved their own request")

    return {"compliance.separation_of_duties": Fact(
        not breaches,
        f"{len(gated)} gated actions, each requested and approved by different named people"
        if not breaches else "; ".join(breaches[:5]))}


def facts(run_id: str, evidence_dir: Path, trail_path: Path) -> dict[str, Fact]:
    """Every fact the platform can state about one run, keyed exactly as `PRODUCES`."""
    found = {}
    found.update(_trail(run_id, trail_path))
    found.update(_compliance(run_id, trail_path))
    found.update(_tests(_read(evidence_dir / "tests.json")))
    found.update(_quality(_read(evidence_dir / "quality.json")))
    found.update(_security(_read(evidence_dir / "security.json")))
    found.update(_supply(_read(evidence_dir / "supply.json")))

    # The contract this module publishes is the key set, so it is checked rather than trusted.
    # Raised and not asserted, for the same reason as the projection in bundle.py: the catalog
    # refuses to load a control naming a key this does not produce, and that refusal is worth
    # nothing if the check behind it disappears under `python -O`.
    if set(found) != set(PRODUCES):
        raise RuntimeError(
            f"collect.facts and collect.PRODUCES disagree: {set(found) ^ set(PRODUCES)}")
    return found


# ------------------------------------------------------------------------------------------
# Turning what a pipeline step produced into the evidence file this module reads back.
#
# These run in the pipeline, beside the step whose result they are recording. They read output
# rather than take the step's word for it, which is the difference between evidence and a
# pipeline asserting its own success: a workflow that was edited to install the policy engine
# from somewhere else would still print a green tick, and would not survive the hash below.
# ------------------------------------------------------------------------------------------

def from_junit(path: Path) -> dict:
    """Test evidence, read out of the suite's own report.

    A suite that skipped the sandbox tests is green and proves nothing about containment, and the
    pass count cannot tell you that, so the skips are read by name rather than counted.
    """
    # nosec B314 - the XML parsed here is written by this build's own test run, in the
    # same job, seconds before. Skipped at the line rather than in a config, so the rule
    # stays live for the next parse somebody adds, which may read something a stranger
    # sent. A blanket skip would make that one invisible.
    root = ElementTree.parse(path).getroot()  # nosec B314
    suite = root if root.tag == "testsuite" else root.find("testsuite")

    total = int(suite.get("tests", 0))
    failed = int(suite.get("failures", 0))
    errors = int(suite.get("errors", 0))
    skipped = int(suite.get("skipped", 0))

    not_exercised = sorted(
        case.get("name", "?") for case in suite.iter("testcase")
        if "test_sandbox" in (case.get("classname") or "")
        and case.find("skipped") is not None)

    return {
        "passed": total - failed - errors - skipped,
        "failed": failed,
        "errors": errors,
        "skipped": skipped,
        "containment_exercised": not not_exercised,
        "containment_tests_skipped": not_exercised,
    }


def supply_evidence(sbom: Path | None = None) -> dict:
    """Supply chain evidence, checked here rather than reported by the step that installed it."""
    reference = supply.sandbox_image()
    verified, detail = verify_image_signature(reference)
    evidence: dict = {
        "image": reference,
        "image_signature_verified": verified,
        "image_signature_detail": detail,
    }

    pin = supply.opa()
    installed = shutil.which("opa")
    if not installed:
        evidence["policy_engine_verified"] = False
        evidence["policy_engine_version"] = "not installed"
        evidence["policy_engine_detail"] = (
            "no opa on PATH, so nothing here can say which binary made the policy decisions")
    else:
        actual = supply.sha256_of(Path(installed))
        matched = actual == pin["sha256"]
        evidence["policy_engine_verified"] = matched
        evidence["policy_engine_version"] = pin["version"]
        evidence["policy_engine_sha256"] = actual
        evidence["policy_engine_detail"] = (
            f"the opa on PATH is {pin['asset']} {pin['version']}, matching its pinned checksum"
            if matched else
            f"the opa on PATH is not the pinned binary: found {actual}, "
            f"pinned {pin['sha256']} for {pin['asset']}")

    if sbom and sbom.exists():
        parsed = json.loads(sbom.read_text(encoding="utf-8"))
        verified, detail = verify_signature(sbom)
        evidence["bill_of_materials"] = {
            "format": parsed.get("bomFormat", "unknown") + "-json",
            "components": len(parsed.get("components", [])),
            "sha256": supply.sha256_of(sbom),
            "signature_verified": verified,
            "signature_detail": detail,
        }
    return evidence


#: Where a detached signature sits beside the thing it signs. One convention, so that whoever
#: receives a bundle does not have to be told where to look.
SIGNATURE_SUFFIX = ".sigstore.json"


def verify_image_signature(reference: str) -> tuple[bool | None, str]:
    """Check the image's signature against the identity allowed to have produced it.

    A different identity from the one that signs the evidence, because a different workflow
    builds the image. One pattern covering both would have to be loose enough to cover both.
    """
    signer = shutil.which("cosign")
    if not signer:
        return None, "cosign is not on PATH, so the image signature was not checked"

    who = supply.signing()
    done = subprocess.run(
        [signer, "verify", reference,
         "--certificate-oidc-issuer", who["issuer"],
         "--certificate-identity-regexp", who["image_identity_regexp"]],
        capture_output=True, text=True)

    if done.returncode != 0:
        tail = (done.stderr.strip().splitlines() or ["no detail"])[-1]
        return False, f"the image signature did not verify: {tail}"
    return True, f"signed by the workflow that built it, verified against {who['issuer']}"


def verify_signature(signed: Path) -> tuple[bool | None, str]:
    """Check the signature beside a file, against the identity this platform will accept.

    Three outcomes rather than two, for the same reason everything else here has three. No
    signer installed is not a bad signature, and neither is a missing signature file: both mean
    nobody checked, and the bundle has to be able to say that instead of reporting a failure
    somebody would then go and investigate.
    """
    signature = signed.with_name(signed.name + SIGNATURE_SUFFIX)
    if not signature.exists():
        return None, f"no signature beside {signed.name}"

    signer = shutil.which("cosign")
    if not signer:
        return None, "cosign is not on PATH, so the signature beside it was not checked"

    who = supply.signing()
    done = subprocess.run(
        [signer, "verify-blob", str(signed),
         "--bundle", str(signature),
         "--certificate-oidc-issuer", who["issuer"],
         "--certificate-identity-regexp", who["identity_regexp"]],
        capture_output=True, text=True)

    if done.returncode != 0:
        return False, (f"the signature beside {signed.name} did not verify against the "
                       f"identity this platform accepts: {done.stderr.strip().splitlines()[-1]}"
                       if done.stderr.strip() else "the signature did not verify")
    return True, f"signed by {who['identity_regexp'].strip('^$')}, verified"


#: What a static analysis finding has to reach before it stops a change. Below it the findings
#: are counted and read, which is a different thing from ignored: the two real defects the first
#: run turned up were both below this line. See docs/decisions.md D18.
STATIC_THRESHOLD = ("MEDIUM", "HIGH")


def security_evidence(secrets: Path | None, image: Path | None, target: str = "",
                      severities: str = "HIGH,CRITICAL",
                      static: Path | None = None) -> dict:
    """Scanner output turned into evidence, with the findings themselves left behind.

    A secret scanner's report contains the secrets. Copying that into an assurance bundle, which
    is then filed somewhere nobody can delete it for a year, is making a second and more durable
    copy of the leak. So what travels is the count, the rule names and the paths.
    """
    evidence: dict = {}

    if secrets is not None and secrets.exists():
        text = secrets.read_text(encoding="utf-8").strip()
        findings = json.loads(text) if text else []
        evidence["secrets"] = {
            "scanner": "gitleaks",
            "scanned": "working tree and history",
            "findings": len(findings),
            "rules": sorted({f.get("RuleID", "?") for f in findings}),
            "paths": sorted({f.get("File", "?") for f in findings})[:20],
        }

    if image is not None and image.exists():
        report = json.loads(image.read_text(encoding="utf-8"))
        vulnerabilities = [v for result in (report.get("Results") or [])
                           for v in (result.get("Vulnerabilities") or [])]
        fixable = [v for v in vulnerabilities if v.get("FixedVersion")]
        evidence["image_vulnerabilities"] = {
            "scanner": "trivy",
            "target": target or report.get("ArtifactName", "?"),
            "severities": severities,
            "total": len(vulnerabilities),
            "fixable": len(fixable),
            "unfixable": len(vulnerabilities) - len(fixable),
            # Named, because "three fixable highs" is a number and these are the work.
            "fixable_ids": sorted({v.get("VulnerabilityID", "?") for v in fixable})[:20],
        }

    if static is not None and static.exists():
        report = json.loads(static.read_text(encoding="utf-8"))
        results = report.get("results") or []
        over = [r for r in results if r.get("issue_severity") in STATIC_THRESHOLD]
        evidence["static_analysis"] = {
            "scanner": "bandit",
            "scanned": "this platform's own source",
            "threshold": STATIC_THRESHOLD[0],
            "above_threshold": len(over),
            "below_threshold": len(results) - len(over),
            "above_threshold_ids": sorted({
                f"{r.get('test_id')} {Path(r.get('filename', '?')).name}:{r.get('line_number')}"
                for r in over})[:20],
        }
    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write one evidence file for the bundle.")
    sub = parser.add_subparsers(dest="what", required=True)

    tests = sub.add_parser("tests", help="read the suite's junit report")
    tests.add_argument("--junit", type=Path, required=True)
    tests.add_argument("--out", type=Path, required=True)

    chain = sub.add_parser("supply", help="check the pins against what is installed")
    chain.add_argument("--sbom", type=Path, default=None)
    chain.add_argument("--out", type=Path, required=True)

    scans = sub.add_parser("security", help="read the scanners' reports, without their findings")
    scans.add_argument("--secrets", type=Path, default=None)
    scans.add_argument("--image", type=Path, default=None)
    scans.add_argument("--target", default="")
    scans.add_argument("--static", type=Path, default=None)
    scans.add_argument("--out", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.what == "tests":
        written = from_junit(args.junit)
    elif args.what == "supply":
        written = supply_evidence(args.sbom)
    else:
        written = security_evidence(args.secrets, args.image, args.target, static=args.static)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(written, indent=2, sort_keys=True), encoding="utf-8")
    print(f"{args.out}: " + ", ".join(f"{k}={v}" for k, v in sorted(written.items())
                                      if not isinstance(v, (dict, list))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
