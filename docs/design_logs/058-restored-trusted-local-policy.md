# 058 — Restored trusted local provider/service policy

Restored generations exclude archived YAML and SQL runtime config, as decision
054 requires. Destination defaults nevertheless lost the current routing home's
local restrictions. Both private activation construction and completed cold
selection now bind policy to the exact current local routing source already
identified by their existing authority. No receipt format changes or copies of
YAML are needed. See the [design and validation report](../../feedback407-local-policy-fix-report.md).

The retained dual-root capability is mandatory for private construction. Cold
startup validates completed selections in both roots. The explicit local section
allowlist excludes database and transport ownership; current source YAML is
ownership/type/link checked. Review/archived/generated sources, missing bindings,
ambiguous nested restore policy and Settings injection refuse. Normal and fresh
recovery settings keep their separate existing path. No provenance, pause,
admission, native custody or explicit service-consent checks are relaxed.

Parent scope clarification (feedback407 refinement): ordinary native restore has
an existing single-restore limit. Native destination activation already refuses
a source with `.atc/selected-home.json`; restoring again from a selected/generated
home requires a separate transaction/routing design and is unsupported here. No
ancestry search, migration or archive-settings execution is introduced. Native
eligibility now checks the exact bound journal home and checkpoint-config parent,
and refuses selected/generated/review/prepared sources before materialization,
intent creation, fencing, source stop or checkpoint. The direct materialization
entry also checks before its owned-channel probe/worker. The Python factory check
remains defense in depth, not permission to attempt a chain.

After the first restore, executable provider/service policy remains in current
original-source `config.yaml`/`config.local.yaml`. The selected destination is not
self-contained: retain the original root and matching completion records. Missing
optional source YAML uses ordinary defaults; invalid/unavailable authority fails
closed. A later cold factory reads current source YAML; an existing app retains
its settings until an authorized settings update. Native future checkpoint config
is destination/config.yaml for checkpoint ownership, not authority to execute
that YAML as restored provider/service policy. The early native check establishes
source eligibility, not a YAML snapshot or guarantee that later config reads
succeed. Mutable YAML is checked again at construction. This retains the trusted,
cooperating same-user/stable-filesystem model; two YAML reads are not atomic and
hostile concurrent filesystem mutation is outside this change.
