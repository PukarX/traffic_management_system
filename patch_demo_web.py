with open('scripts/demo_web.py', 'r') as f:
    content = f.read()

target = """            # ── Apply Actions ────────────────────────────────────────────────────────
            for i, tls_id in enumerate(tls_ids):
                if tls_id in sim_data["disabled_tls"]:
                    continue"""

replacement = """            # ── Apply Actions ────────────────────────────────────────────────────────
            disabled_list = sim_data["disabled_tls"]
            global_disabled = "ALL" in disabled_list
            for i, tls_id in enumerate(tls_ids):
                # Manual overrides (Global AI Safety or per-junction)
                if global_disabled or tls_id in disabled_list:
                    continue
                
                # Auto-Recovery mechanism: if junction is stalled, let standard SUMO program clear it
                if _stall_state.get(str(i), {}).get("active", False):
                    continue"""

# Try to replace the original target
if target in content:
    content = content.replace(target, replacement)
else:
    # Try alternative target if the previous patch partially succeeded
    alt_target = """            # ── Apply Actions ────────────────────────────────────────────────────────
            disabled_list = sim_data["disabled_tls"]
            global_disabled = "ALL" in disabled_list
            for i, tls_id in enumerate(tls_ids):
                if global_disabled or tls_id in disabled_list:
                    continue"""
    if alt_target in content:
        content = content.replace(alt_target, replacement)

with open('scripts/demo_web.py', 'w') as f:
    f.write(content)
