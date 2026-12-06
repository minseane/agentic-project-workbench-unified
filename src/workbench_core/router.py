"""All-partition Skill selection with separate local-read and native-host evidence."""
from .host import adapter
from .retrieval import _NEGATION_HEAD_RE, phrase_in, positive_query, search, words


def _tier(item):
    """Keep the legacy display tier while treating it as provenance, not priority."""
    return "main" if item.get("partition") == "main" else "secondary"


def _summary(item, rationale, score=None, matched=(), host_assessment="AVAILABLE"):
    summary = {
        "id": item["id"],
        "path": item.get("path"),
        "sha256": item.get("sha256"),
        "partition": item["partition"],
        "source_version": item.get("source_version"),
        "status": "selected",
        "rationale": rationale,
        "score": score,
        "matched": list(matched),
        "host_assessment": host_assessment,
    }
    if isinstance(item.get("reference_hashes"), dict):
        summary["reference_hashes"] = dict(item["reference_hashes"])
    if isinstance(item.get("source"), dict):
        summary["source"] = dict(item["source"])
    return summary


def _resolve_scope(project_scope, valid_scopes, scope_aliases):
    if not project_scope:
        return None
    raw = project_scope.strip()
    if not raw:
        raise ValueError("project_scope must not be empty")
    alias_map = {k.casefold(): v for k, v in (scope_aliases or {}).items()}
    mapped = alias_map.get(raw.casefold(), raw)
    if valid_scopes is not None:
        by_case = {s.casefold(): s for s in valid_scopes}
        resolved = by_case.get(mapped.casefold())
        if resolved is None:
            raise ValueError(f"unknown project_scope: {project_scope}")
        return resolved
    return mapped


def _in_scope(item, resolved_scope):
    if not resolved_scope or "project_scopes" not in item:
        return True
    scopes = item["project_scopes"]
    return resolved_scope in scopes or "GENERAL" in scopes


def _resolve_mechanism_tie(viable, query, mechanisms, lead, *, names=False, same_description=False):
    clusters = (mechanisms or {}).get("clusters", [])
    if not clusters:
        return None, None, set()
    tied_indices = {0}
    if names:
        tied_indices.update(range(len(viable)))
    if same_description:
        lead_desc = words(lead["item"].get("description"))
        for idx, h in enumerate(viable):
            if h.get("score") == lead.get("score") or words(h["item"].get("description")) == lead_desc:
                tied_indices.add(idx)
    if lead.get("score") is not None:
        margin = max(0.18, lead["score"] * 0.08)
        for idx, h in enumerate(viable):
            if h.get("score") is not None and lead["score"] - h["score"] <= margin:
                tied_indices.add(idx)
    tied = [viable[idx] for idx in sorted(tied_indices)]
    tied_ids = {h["item"]["id"] for h in tied}
    if len(tied_ids) < 2:
        return None, None, set()

    for cluster in clusters:
        cluster_ids = (
            set(cluster.get("canonical_owner", []))
            | set(cluster.get("siblings_or_aliases", []))
            | set(cluster.get("distinct_mechanism", {}).keys())
            | set(cluster.get("demote_or_conflict", []))
        )
        if not tied_ids <= cluster_ids:
            continue
        distinct_map = cluster.get("distinct_mechanism", {})
        distinct_hits = [
            h for h in tied
            if any(phrase_in(phrase, query) for phrase in distinct_map.get(h["item"]["id"], []))
        ]
        if len(distinct_hits) == 1:
            return distinct_hits[0], f"MECHANISM_DISTINCT:{cluster['cluster_id']}", tied_ids
        owner_order = list(cluster.get("canonical_owner", []))
        owners = set(owner_order)
        owner_hits = [h for h in tied if h["item"]["id"] in owners]
        non_owner_hits = [h for h in tied if h["item"]["id"] not in owners]
        if len(owner_hits) == 1 and non_owner_hits:
            return owner_hits[0], f"MECHANISM_OWNER:{cluster['cluster_id']}", tied_ids
        if len(owner_hits) >= 2:
            by_id = {h["item"]["id"]: h for h in owner_hits}
            for preferred_id in owner_order:
                if preferred_id in by_id:
                    return by_id[preferred_id], f"MECHANISM_OWNER:{cluster['cluster_id']}", tied_ids
    return None, None, set()


def route(registry, query, *, host="codex", secondary=False, supporting=None, contract=None,
          project_scope=None, include_cold=False, mechanisms=None, valid_scopes=None,
          scope_aliases=None, root=None):
    """Select/read-plan Skills without treating host-native invocation as local access.

    By default, Main, Secondary and Secondary Design are ranked together. The
    secondary flag is retained as an explicit secondary-only filter for legacy
    callers. Host compatibility and dependency assessments are diagnostics;
    only capabilities explicitly required by the JOB contract are hard gates.
    """
    runtime = adapter(host, root=root)
    if project_scope is not None or include_cold:
        has_v2_meta = (
            registry.get("schema_version") == 2
            or (
                bool(registry.get("canonical"))
                and all("project_scopes" in item and "lifecycle_tier" in item for item in registry["canonical"])
            )
        )
        if not has_v2_meta:
            raise ValueError("--project-scope and --include-cold require a v2 registry with project_scopes and lifecycle_tier")
    resolved_scope = _resolve_scope(project_scope, valid_scopes, scope_aliases)
    if mechanisms is None and isinstance(registry, dict):
        mechanisms = registry.get("mechanisms")
    exclusions = {item.casefold() for item in registry["exclusions"]}
    canonical = {item["id"].casefold(): item for item in registry["canonical"]}
    inactive = {
        item.get("key", item["id"]).casefold(): item
        for item in registry["candidates"] + registry["variants"]
    }
    rejected = []
    warnings = []
    host_assessments = {}
    native_capability = runtime.capability("skill:native-invoke")
    discovery_capability = runtime.capability("skill:local-discovery")
    result = dict(
        status="NO_MATCH",
        tier=None,
        primary=None,
        supporting=[],
        rejected=rejected,
        warnings=warnings,
        host_assessments=host_assessments,
        searched=[],
        host=host,
        project_scope=resolved_scope,
        include_cold=bool(include_cold),
        local_catalog_access="CORE_OWNED_HASH_BOUND_LOADER",
        native_invocation="NOT_EXECUTED_BY_ROUTER",
        host_capabilities={
            "skill:native-invoke": native_capability,
            "skill:local-discovery": discovery_capability,
        },
        plan=None,
    )
    denied = set()

    def reject(key, reason, score=None, detail=None):
        pair = (key, reason)
        if pair not in denied:
            rejected.append(dict(id=key, reason=reason, score=score, detail=detail))
            denied.add(pair)

    def assess_host(item):
        status = runtime.assess(item)
        host_assessments[item["id"]] = status
        if status != "AVAILABLE":
            warning = dict(
                id=item["id"],
                reason=status,
                detail=item.get("dependencies") or item.get("compatibility") or item.get("supported_hosts"),
                effect="ADVISORY_ONLY_FOR_LOCAL_SELECTION",
            )
            if warning not in warnings:
                warnings.append(warning)
        return status

    def eligible(item, score=None, *, exact_lookup=False):
        key = item["id"]
        if key.casefold() in exclusions:
            reject(key, "NO_ROUTE", score)
            return False
        if not _in_scope(item, resolved_scope):
            reject(key, "OUT_OF_PROJECT_SCOPE", score, resolved_scope)
            return False
        is_cold = item.get("lifecycle_tier") == "COLD_ARCHIVE"
        if is_cold:
            if not include_cold and not exact_lookup:
                reject(key, "COLD_ARCHIVED_NOISE", score, item.get("demotion_reason"))
                return False
        elif item["status"] != "canonical" or item["route_enabled"] is not True:
            reject(key, "ROUTE_DISABLED", score)
            return False
        positive_q = positive_query(query)
        anti = next(
            (
                trigger for trigger in item.get("negative_triggers", [])
                if phrase_in(trigger, query if _NEGATION_HEAD_RE.search(trigger) else positive_q)
            ),
            None,
        )
        if anti:
            reject(key, "ANTI_TRIGGER", score, anti)
            return False
        if is_cold:
            warning = dict(
                id=key,
                reason="COLD_ARCHIVE_INCLUDED" if include_cold else "COLD_ARCHIVE_EXACT_ID",
                detail=item.get("demotion_reason"),
                effect="ADVISORY_ONLY_FOR_LOCAL_SELECTION",
            )
            if warning not in warnings:
                warnings.append(warning)
        # Host assessment is intentionally deferred until the item is an
        # exact, strong, or explicitly requested supporting Skill. Weak lexical
        # candidates must not create irrelevant host/dependency warnings.
        return True

    query = query.strip()
    exact = query.casefold()
    if exact in exclusions:
        reject(exact, "NO_ROUTE")
        return result
    if exact in inactive:
        item = inactive[exact]
        reason = "CANDIDATE_NOT_ENABLED" if item["status"] == "candidate" else "VARIANT_NOT_PROMOTED"
        reject(exact, reason, detail=item.get("dependencies"))
        return result

    if contract:
        missing = {
            cap: runtime.capability(cap)
            for cap in contract.required_capabilities
            if runtime.capability(cap) != "AVAILABLE"
        }
        if missing:
            result.update(
                status="NEEDS_REVIEW",
                missing_capabilities=missing,
                review_reason="EXPLICIT_JOB_REQUIRED_CAPABILITY_NOT_AVAILABLE",
            )
            return result

    all_items = [
        item for item in canonical.values()
        if _in_scope(item, resolved_scope)
        and (include_cold or item.get("lifecycle_tier") != "COLD_ARCHIVE")
    ]
    partitions = sorted({item.get("partition", "unknown") for item in all_items})
    if secondary:
        items = [item for item in all_items if item.get("partition") != "main"]
        result["searched"] = sorted({item.get("partition", "unknown") for item in items})
    else:
        # Search every canonical source partition in one ranking pass. The
        # partition name is provenance only; it is not a relevance score.
        items = all_items
        result["searched"] = partitions

    primary = None
    exact_item = canonical.get(exact)
    if exact_item and (not secondary or exact_item.get("partition") != "main"):
        primary = exact_item
        if not eligible(primary, exact_lookup=True):
            result["status"] = "NO_MATCH"
            return result
        assessment = assess_host(primary)
        result.update(
            tier=_tier(primary),
            primary=_summary(primary, "EXACT_ID", host_assessment=assessment),
        )
    else:
        names = [
            item for item in items
            if item.get("name") and item["name"].casefold() == exact
        ]
        hits = search(items, query) if not names else [
            {"item": item, "score": None, "strong": True, "matched": [], "trigger": None}
            for item in names
        ]
        viable = []
        for hit in hits:
            item, score = hit["item"], hit["score"]
            if not eligible(item, score):
                continue
            if hit["strong"]:
                assess_host(item)
                viable.append(hit)
            else:
                reject(item["id"], "WEAK_LEXICAL_MATCH", score, hit["matched"])

        if not viable:
            return result

        lead = viable[0]
        runner_up = viable[1] if len(viable) > 1 else None
        margin = max(0.18, lead["score"] * 0.08) if lead.get("score") is not None else 0.0
        within_margin = bool(
            runner_up
            and (
                lead.get("score") is None
                or runner_up.get("score") is None
                or lead["score"] - runner_up["score"] <= margin
            )
        )
        lead_desc = words(lead["item"].get("description"))
        same_desc_ids = {
            h["item"]["id"] for h in viable if words(h["item"].get("description")) == lead_desc
        }
        same_description = len(same_desc_ids) >= 2
        winner = lead
        rationale = "EXACT_NAME" if names else (
            f"TRIGGER:{lead['trigger']}" if lead["trigger"] else "BM25"
        )
        if runner_up and (names or same_description or within_margin):
            winner, tie_rationale, tied_ids = _resolve_mechanism_tie(
                viable, positive_query(query), mechanisms, lead,
                names=bool(names), same_description=bool(same_description),
            )
            if winner is None:
                if names:
                    ambiguous = [h["item"]["id"] for h in viable]
                else:
                    ambig_ids = set(same_desc_ids) if same_description else set()
                    for h in viable:
                        if (
                            lead.get("score") is None
                            or h.get("score") is None
                            or lead["score"] - h["score"] <= margin
                        ):
                            ambig_ids.add(h["item"]["id"])
                    ambiguous = [h["item"]["id"] for h in viable if h["item"]["id"] in ambig_ids]
                if len(ambiguous) >= 2:
                    for hit in viable:
                        reject(hit["item"]["id"], "AMBIGUOUS", hit["score"], hit["matched"])
                    result.update(
                        status="NEEDS_REVIEW",
                        tier=_tier(lead["item"]),
                        ambiguous_candidates=ambiguous,
                    )
                    return result
                winner = lead
            else:
                rationale = tie_rationale
            for hit in viable:
                if hit is not winner:
                    reason = "MECHANISM_TIEBREAK" if hit["item"]["id"] in tied_ids else "LOWER_SCORE"
                    reject(hit["item"]["id"], reason, hit["score"], hit["matched"])
        elif (
            runner_up
            and mechanisms
            and not lead.get("trigger")
            and not runner_up.get("trigger")
            and lead["matched"]
            and lead["matched"] == runner_up["matched"]
        ):
            cluster_winner, tie_rationale, tied_ids = _resolve_mechanism_tie(
                [lead, runner_up], positive_query(query), mechanisms, lead, names=True,
            )
            if cluster_winner is not None and (
                cluster_winner is lead or (tie_rationale and tie_rationale.startswith("MECHANISM_DISTINCT:"))
            ):
                winner = cluster_winner
                rationale = tie_rationale
                for hit in viable:
                    if hit is not winner:
                        reason = "MECHANISM_TIEBREAK" if hit["item"]["id"] in tied_ids else "LOWER_SCORE"
                        reject(hit["item"]["id"], reason, hit["score"], hit["matched"])
            else:
                for hit in viable[1:]:
                    reject(hit["item"]["id"], "LOWER_SCORE", hit["score"], hit["matched"])
        else:
            for hit in viable[1:]:
                reject(hit["item"]["id"], "LOWER_SCORE", hit["score"], hit["matched"])

        primary = winner["item"]
        assessment = host_assessments.get(primary["id"], "AVAILABLE")
        result.update(
            tier=_tier(primary),
            primary=_summary(primary, rationale, winner["score"], winner["matched"], assessment),
        )

    selected = [primary]
    for key, reason in (supporting or {}).items():
        normalized = key.casefold()
        if normalized in exclusions:
            reject(key, "NO_ROUTE")
        elif normalized in inactive:
            reject(
                key,
                "VARIANT_NOT_PROMOTED" if inactive[normalized]["status"] == "variant"
                else "CANDIDATE_NOT_ENABLED",
            )
        elif normalized not in canonical:
            reject(key, "UNKNOWN_SUPPORT")
        elif not isinstance(reason, str) or not reason.strip():
            reject(key, "SUPPORT_NEEDS_RATIONALE")
        elif any(item["id"].casefold() == normalized for item in selected):
            reject(key, "DUPLICATE")
        else:
            item = canonical[normalized]
            conflicts = set(item.get("conflicts_with", []))
            if any(
                other["id"] in conflicts or item["id"] in other.get("conflicts_with", [])
                for other in selected
            ):
                reject(key, "SKILL_CONFLICT")
            elif eligible(item, exact_lookup=True):
                assessment = assess_host(item)
                result["supporting"].append(
                    _summary(item, reason.strip(), host_assessment=assessment)
                )
                selected.append(item)

    result["status"] = "SELECTED"
    result["plan"] = dict(
        job_id=contract.job_id if contract else None,
        integrator=contract.integrator if contract else None,
        objective=contract.objective if contract else None,
        skill_ids=[item["id"] for item in selected],
        stages=[
            "check inputs",
            "read selected instructions",
            "integrator executes approved work",
            "verify output contract",
            "record feedback",
        ],
        local_read_required=True,
        local_read_owner="CORE_HASH_BOUND_LOADER",
        executes_skills=False,
        native_invocation="NOT_EXECUTED_BY_ROUTER",
        host_native_skill_capability=native_capability,
        host_skill_discovery=discovery_capability,
        host_warnings=list(warnings),
        grants_permissions=False,
        acceptance_criteria=list(contract.acceptance_criteria) if contract else [],
    )
    return result
