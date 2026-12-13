/* Skills Portal, Compact Tree, and Comparison Cards renderer + progressive fallback.
   Supports both the 3-layer client-side JSON + locale pack architecture (#classes-root /
   #skills-root[data-skills-url]) and legacy SSR progressive enhancement. */
(() => {
  const FACT_LABELS = {
    reqlevel: ["skills.fact.reqlevel", "Required level"],
    maxlvl: ["skills.fact.maxlvl", "Maximum hard points"],
    mana: ["skills.fact.mana", "Mana cost"],
    lvlmana: ["skills.fact.lvlmana", "Mana per level"],
    etype: ["skills.fact.etype", "Damage element"],
    missile_range: ["skills.fact.missile_range", "Missile range"],
    skill_tree_page: ["skills.fact.skill_tree_page", "Skill tree page"],
    full_damage_targets: ["skills.fact.full_damage_targets", "{record} · Full-damage targets"],
    ally_healing: ["skills.fact.ally_healing", "{record} · Ally healing"],
  };

  const PROC_LABELS = {
    melee_splash: ["skills.fact.proc_melee_splash", "Melee Splash"],
    on_striking: ["skills.fact.proc_on_striking", "Chance to Cast on Striking"],
    on_attack: ["skills.fact.proc_on_attack", "Chance to Cast on Attack"],
    on_kill: ["skills.fact.proc_on_kill", "Chance to Cast on Kill"],
  };

  const i18n = (() => {
    try {
      const el = typeof document !== "undefined" && typeof document.querySelector === "function"
        ? document.querySelector("#wiki-i18n")
        : null;
      if (el && el.textContent) {
        const parsed = JSON.parse(el.textContent);
        return parsed && typeof parsed === "object" ? parsed : {};
      }
    } catch {}
    return {};
  })();

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function normalizeText(value) {
    return String(value ?? "")
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function tUi(key, fallback, vars) {
    if (typeof window !== "undefined" && window.WikiI18n && typeof window.WikiI18n.tUi === "function") {
      return window.WikiI18n.tUi(key, fallback, vars);
    }
    let template = Object.prototype.hasOwnProperty.call(i18n, key) && i18n[key]
      ? String(i18n[key])
      : String(fallback ?? key);
    if (vars) {
      Object.keys(vars).forEach((name) => {
        template = template.replaceAll(`{${name}}`, String(vars[name] ?? ""));
      });
    }
    return template;
  }

  function activeLocaleCode() {
    if (typeof window !== "undefined" && window.WikiI18n && typeof window.WikiI18n.getLocale === "function") {
      return window.WikiI18n.getLocale() || "enUS";
    }
    const loc = typeof document !== "undefined" && document.body && document.body.dataset && document.body.dataset.locale;
    return String(loc || "enUS").trim() || "enUS";
  }

  function defaultLocaleCode() {
    if (typeof window !== "undefined" && window.WikiI18n && typeof window.WikiI18n.getDefaultLocale === "function") {
      return window.WikiI18n.getDefaultLocale() || "enUS";
    }
    return activeLocaleCode();
  }

  function resolveString(stringsMap, key, fallback = "") {
    const clean = String(key ?? "").trim();
    if (!clean) return String(fallback ?? "");
    if (stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, clean) && stringsMap[clean] !== undefined && stringsMap[clean] !== "") {
      return String(stringsMap[clean]);
    }
    return String(fallback || clean);
  }

  function siteRootPath() {
    if (typeof document === "undefined" || !document.body || !document.body.dataset) return "../";
    return document.body.dataset.siteRoot || "../";
  }

  function createStringsLoader(stringsRoot) {
    const cache = {};
    const defaultLoc = defaultLocaleCode();
    try {
      const inline = typeof document !== "undefined" && typeof document.querySelector === "function"
        ? document.querySelector("#skills-strings")
        : null;
      if (inline && inline.textContent) {
        const parsed = JSON.parse(inline.textContent);
        if (parsed && typeof parsed === "object") {
          cache[defaultLoc] = parsed;
        }
      }
    } catch {}

    return async (localeCode) => {
      const code = String(localeCode || defaultLoc).trim() || defaultLoc;
      if (cache[code]) return cache[code];
      if (!stringsRoot || typeof fetch !== "function") return cache[defaultLoc] || {};
      try {
        const resp = await fetch(`${stringsRoot}${encodeURIComponent(code)}.json`);
        if (resp && resp.ok) {
          const pack = await resp.json();
          if (pack && typeof pack === "object") {
            cache[code] = pack;
            return pack;
          }
        }
      } catch {}
      return cache[defaultLoc] || {};
    };
  }

  function statusBadgeLabel(statusVal, newLabel) {
    if (statusVal === "added") return tUi("status.mod_only", `${newLabel} Only`, { new_label: newLabel });
    if (statusVal === "modified") return tUi("status.modified", "Modified");
    if (statusVal === "removed") return tUi("status.removed", "Removed");
    return tUi("status.unchanged", "Unchanged");
  }

  function skillOneLiner(descText, limit = 110) {
    for (const line of String(descText || "").split(/\r?\n/)) {
      const clean = line.trim().replace(/\s+/g, " ");
      if (!clean) continue;
      return clean.length <= limit ? clean : `${clean.slice(0, limit - 1).trimEnd()}…`;
    }
    return "";
  }

  function tokenizeComparison(text) {
    return String(text || "").match(/\d+(?:[.\-]\d+)*%?|\p{L}+|\s+|./gu) || [];
  }

  function highlightComparison(value, baseline, side, status) {
    const text = String(value ?? "");
    const other = String(baseline ?? "");
    if (!text) return '<span class="diff-empty">&mdash;</span>';
    if (status === "added" || status === "removed" || status === "same" || status === "unchanged" || !other || text === other) {
      return escapeHtml(text);
    }
    const oldTokens = tokenizeComparison(side === "old" ? text : other);
    const newTokens = tokenizeComparison(side === "new" ? text : other);
    const n = oldTokens.length;
    const m = newTokens.length;
    if (n * m > 8000) return escapeHtml(text);

    const dp = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i -= 1) {
      for (let j = m - 1; j >= 0; j -= 1) {
        dp[i][j] = oldTokens[i] === newTokens[j]
          ? 1 + dp[i + 1][j + 1]
          : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    const out = [];
    let i = 0;
    let j = 0;
    const cls = side === "old" ? "diff-token-old" : "diff-token-new";
    while (i < n && j < m) {
      if (oldTokens[i] === newTokens[j]) {
        if (side === "old") out.push(escapeHtml(oldTokens[i]));
        else out.push(escapeHtml(newTokens[j]));
        i += 1;
        j += 1;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        if (side === "old") out.push(`<mark class="diff-token ${cls}">${escapeHtml(oldTokens[i])}</mark>`);
        i += 1;
      } else {
        if (side === "new") out.push(`<mark class="diff-token ${cls}">${escapeHtml(newTokens[j])}</mark>`);
        j += 1;
      }
    }
    while (i < n) {
      if (side === "old") out.push(`<mark class="diff-token ${cls}">${escapeHtml(oldTokens[i])}</mark>`);
      i += 1;
    }
    while (j < m) {
      if (side === "new") out.push(`<mark class="diff-token ${cls}">${escapeHtml(newTokens[j])}</mark>`);
      j += 1;
    }
    return out.join("");
  }

  function formatDamageSide(sideDamage, points, maxSynergies, stringsMap) {
    if (!sideDamage) return "—";
    const cap = Number(sideDamage.cap || 20);
    const level = Number.isFinite(points) ? Math.min(cap, Math.max(1, Math.trunc(points))) : cap;
    const preset = maxSynergies ? "max" : "none";
    const lines = [tUi("skills.damage_points_line", "{level} hard points", { level })];
    for (const comp of sideDamage.components || []) {
      const pair = comp.presets && comp.presets[preset] && comp.presets[preset][level - 1];
      if (!pair) continue;
      const label = comp.label_key
        ? resolveString(stringsMap, comp.label_key, comp.fallback_label || comp.code || "")
        : (comp.fallback_label || comp.code || "");
      lines.push(`${label} ${pair[0]}–${pair[1]}`);
    }
    if (sideDamage.omitted && sideDamage.omitted.length) {
      lines.push(tUi("skills.damage_unavailable", "Unavailable here: {list}", { list: sideDamage.omitted.join(", ") }));
    }
    return lines.join("\n");
  }

  function factLabel(fact, stringsMap) {
    const spec = FACT_LABELS[fact.key];
    if (!spec) return String(fact.key || "");
    return tUi(spec[0], spec[1], { record: fact.record_key || "" });
  }

  function procLabel(procKey) {
    const spec = PROC_LABELS[procKey];
    if (!spec) return String(procKey || "");
    return tUi(spec[0], spec[1]);
  }

  function matchesProcFilters(skill, filters) {
    const flags = skill.proc_flags || {};
    if (filters.splash && flags.melee_splash !== "1") return false;
    if (filters.striking && flags.on_striking !== "1") return false;
    if (filters.attack && flags.on_attack !== "1") return false;
    if (filters.kill && flags.on_kill !== "1") return false;
    return true;
  }

  // ── Classes Portal Renderer ───────────────────────────────────────────────

  function renderClassesIndex(rootEl, payload, stringsMap, query) {
    const classes = Array.isArray(payload && payload.classes) ? payload.classes : [];
    const rootPrefix = siteRootPath();
    const terms = normalizeText(query).split(" ").filter(Boolean);
    const cards = [];
    for (const cls of classes) {
      const title = resolveString(stringsMap, cls.name_key, cls.fallback_name || cls.class_id || "");
      const skillTerms = (cls.skills || []).flatMap((sk) => {
        const sname = resolveString(stringsMap, sk.name_key, sk.fallback_name || sk.id || "");
        return sk.id && normalizeText(sk.id) !== normalizeText(sname) ? [sname, sk.id] : [sname];
      });
      const haystack = normalizeText([title, ...skillTerms].join(" "));
      if (terms.length && !terms.every((t) => haystack.includes(t))) continue;
      const summary = tUi("classes.skills_count", "{count} skills", { count: Number(cls.skill_count || (cls.skills || []).length) });
      cards.push(
        `<a class="portal" href="${escapeHtml(rootPrefix)}classes/${escapeHtml(cls.class_slug)}/" data-skill-class>`
        + `<span class="portal-icon"><svg aria-hidden="true"><use href="#i-class"/></svg></span>`
        + `<h3>${escapeHtml(title)}</h3>`
        + `<p>${escapeHtml(summary)}</p>`
        + `</a>`
      );
    }
    rootEl.innerHTML = cards.join("");
    return cards.length;
  }

  // ── Compact Class Skills Renderer ─────────────────────────────────────────

  function renderCompactSkills(rootEl, clsEntry, stringsMap, filters, openState) {
    const groups = Array.isArray(clsEntry && clsEntry.groups) ? clsEntry.groups : [];
    const skillBySlug = new Map((clsEntry && clsEntry.skills ? clsEntry.skills : []).map((s) => [s.slug, s]));
    const terms = normalizeText(filters.query).split(" ").filter(Boolean);

    const visibleSkills = [];
    const groupHtmlParts = [];

    for (const grp of groups) {
      const grpTitle = grp.tab_key
        ? resolveString(stringsMap, grp.tab_key, grp.fallback_title || grp.key)
        : tUi("skills.tree_other", grp.fallback_title || "Other / Retired");

      const cardParts = [];
      for (const slug of grp.skill_slugs || []) {
        const sk = skillBySlug.get(slug);
        if (!sk) continue;
        if (!matchesProcFilters(sk, filters)) continue;

        const name = resolveString(stringsMap, sk.name_key, sk.fallback_name || sk.id || "");
        const desc = sk.tooltip_new_key && stringsMap && Object.prototype.hasOwnProperty.call(stringsMap, sk.tooltip_new_key)
          ? String(stringsMap[sk.tooltip_new_key] || "")
          : "";
        const effects = sk.classic_effects || [];
        const procRows = sk.classic_proc_rows || [];
        const mechRows = sk.mechanic_rows || [];
        const synRows = sk.classic_synergies || [];

        const searchBlob = normalizeText([
          name,
          sk.id || "",
          desc,
          ...effects.map((e) => resolveString(stringsMap, e.label_key, e.fallback_label || "")),
          ...procRows.map((p) => `${procLabel(p.key)} ${p.value || ""}`),
          ...mechRows.map((m) => `${m.label || ""} ${m.value || ""}`),
          ...synRows.map((s) => `${resolveString(stringsMap, s.skill_key, s.fallback_skill || "")} ${resolveString(stringsMap, s.syn_key, "")}`),
        ].join(" "));

        if (terms.length && !terms.every((t) => searchBlob.includes(t))) continue;

        visibleSkills.push({ slug: sk.slug, name });
        const flags = sk.proc_flags || {};
        const pills = [];
        if (flags.melee_splash === "1") pills.push('<span class="slvl-pill is-proc">Splash</span>');
        if (flags.on_striking === "1") pills.push('<span class="slvl-pill is-proc">On Strike</span>');
        if (flags.on_attack === "1") pills.push('<span class="slvl-pill is-proc">On Attack</span>');
        if (flags.on_kill === "1") pills.push('<span class="slvl-pill is-proc">On Kill</span>');
        if (flags.melee_splash === "unknown") {
          pills.push('<span class="slvl-pill is-proc-warn">Procs?</span>');
        } else if (sk.proc_blocked_notable && flags.melee_splash !== "1" && flags.on_striking !== "1" && flags.on_attack !== "1" && flags.on_kill !== "1") {
          pills.push('<span class="slvl-pill is-proc-no">No Procs</span>');
        }

        const oneliner = skillOneLiner(desc);
        let subtitleHtml = "";
        if (oneliner) {
          subtitleHtml = `<span class="skill-oneliner">${escapeHtml(oneliner)}</span>`;
        } else if (sk.work_in_progress) {
          subtitleHtml = '<span class="skill-oneliner" style="color:var(--faint)">Scaling data pending</span>';
        } else if (effects.length) {
          subtitleHtml = `<span class="skill-oneliner">${effects.length} tracked effects</span>`;
        }

        let bodyHtml = "";
        if (desc) bodyHtml += `<p class="skill-desc">${escapeHtml(desc)}</p>`;
        if (sk.work_in_progress) {
          bodyHtml += '<p class="wip-note">Scaling data for this skill is still being compiled and may be incomplete.</p>';
        }
        if (effects.length) {
          const effRowsHtml = effects.map((eff) => {
            const effLabel = resolveString(stringsMap, eff.label_key, eff.fallback_label || "");
            return (
              `<tr>`
              + `<td>${escapeHtml(effLabel)}</td>`
              + `<td class="scale-note">${escapeHtml(eff.scaling)}</td>`
              + `<td>${escapeHtml(eff.l1)}</td>`
              + `<td>${escapeHtml(eff.l10)}</td>`
              + `<td>${escapeHtml(eff.l20)}</td>`
              + `<td>${escapeHtml(eff.l20_soft10)}</td>`
              + `<td>${escapeHtml(eff.limit)}</td>`
              + `<td class="scale-formula">${escapeHtml(eff.formula || "—")}</td>`
              + `</tr>`
            );
          }).join("");
          bodyHtml += (
            `<div class="table-wrap"><table class="scale-table"><thead><tr>`
            + `<th>Effect</th><th>Scaling</th><th>L1</th><th>L10</th><th>L20</th>`
            + `<th title="20 hard points + 10 soft skills (L30) with maxed hard-point synergies — synergies are not boosted by soft skills; before mastery &amp; gear">L20 +10 Soft (Max Syn)</th>`
            + `<th title="Maximum possible value">Cap</th><th class="formula-col">Formula</th>`
            + `</tr></thead><tbody>${effRowsHtml}</tbody></table></div>`
          );
        }
        if (procRows.length) {
          const chips = procRows.map((p) => {
            const cls = p.triggers === true ? " is-proc-yes" : p.triggers === null ? " is-proc-warn" : "";
            return (
              `<div class="synergy-chip${cls}">`
              + `<span class="syn-name">${escapeHtml(procLabel(p.key))}</span>`
              + `<span class="syn-divider">&middot;</span>`
              + `<span class="syn-effect">${escapeHtml(p.value)}</span>`
              + `</div>`
            );
          }).join("");
          bodyHtml += `<div><p class="section-kicker">${escapeHtml(tUi("skills.section.procs", "Proc & hit triggers"))}</p><div class="synergy-row">${chips}</div></div>`;
        }
        if (mechRows.length) {
          const rowsHtml = mechRows.map((m) => (
            `<div class="mech-row is-cat-${escapeHtml(m.category || "delivery")}">`
            + `<dt class="mech-label">${escapeHtml(m.label)}</dt>`
            + `<dd class="mech-value">${escapeHtml(m.value)}</dd>`
            + `</div>`
          )).join("");
          bodyHtml += `<div><p class="section-kicker">Mechanics &amp; notes</p><dl class="mech-list">${rowsHtml}</dl></div>`;
        }
        if (synRows.length) {
          const synChips = synRows.map((s) => {
            const sName = resolveString(stringsMap, s.skill_key, s.fallback_skill || "");
            const sEff = resolveString(stringsMap, s.syn_key, "");
            return (
              `<div class="synergy-chip">`
              + `<span class="syn-name">${escapeHtml(sName)}</span>`
              + `<span class="syn-divider">&middot;</span>`
              + `<span class="syn-effect">${escapeHtml(sEff)}</span>`
              + `</div>`
            );
          }).join("");
          bodyHtml += `<div><p class="section-kicker">${escapeHtml(tUi("skills.section.synergies", "Synergies"))}</p><div class="synergy-row">${synChips}</div></div>`;
        }

        const isOpen = openState && openState.has(sk.slug) ? openState.get(sk.slug) : true;
        cardParts.push(
          `<details class="skill-card-outer" id="${escapeHtml(sk.slug)}" data-skill-card data-status="all"${isOpen ? " open" : ""}>`
          + `<summary class="skill-head">`
          + `<span class="skill-icon"><svg aria-hidden="true"><use href="#i-bolt"/></svg></span>`
          + `<span class="skill-head-text"><span class="skill-name">${escapeHtml(name)}</span>${subtitleHtml}</span>`
          + `<span class="skill-level-pills">${pills.join("")}</span>`
          + `</summary>`
          + `<div class="skill-body">${bodyHtml}</div>`
          + `</details>`
        );
      }

      if (cardParts.length) {
        groupHtmlParts.push(
          `<details class="skill-tree-section" data-skill-group open>`
          + `<summary class="skill-tree-summary section-head"><h2>${escapeHtml(grpTitle)}</h2><span class="skill-tree-count">${cardParts.length}</span></summary>`
          + `<div class="skill-list">${cardParts.join("")}</div>`
          + `</details>`
        );
      }
    }

    const totalCount = skillBySlug.size;
    let jumpHtml = "";
    if (visibleSkills.length) {
      const jumpLinks = visibleSkills.map((s) => (
        `<a class="jump-link" href="#${escapeHtml(s.slug)}" data-jump-target="${escapeHtml(s.slug)}">${escapeHtml(s.name)}</a>`
      )).join("");
      jumpHtml = (
        `<details class="jump-panel" open>`
        + `<summary class="jump-panel-summary">Jump to skill <span class="skill-tree-count" id="skill-jump-count">${visibleSkills.length}</span></summary>`
        + `<div class="jump-grid" aria-label="Jump to skill">${jumpLinks}</div>`
        + `</details>`
      );
    }

    const emptyHtml = visibleSkills.length === 0
      ? `<p id="skill-empty" class="muted">${escapeHtml(tUi("skills.empty", "No skills match these filters."))}</p>`
      : `<p id="skill-empty" class="muted" hidden>${escapeHtml(tUi("skills.empty", "No skills match these filters."))}</p>`;

    rootEl.innerHTML = `${jumpHtml}${emptyHtml}${groupHtmlParts.join("")}`;
    return { visible: visibleSkills.length, total: totalCount };
  }

  // ── Comparison Cards Renderer ─────────────────────────────────────────────

  function renderCardSkills(rootEl, clsEntry, stringsMap, filters, oldLabel, newLabel) {
    const skills = Array.isArray(clsEntry && clsEntry.skills) ? clsEntry.skills : [];
    const terms = normalizeText(filters.query).split(" ").filter(Boolean);
    const statusVal = String(filters.status || "all");
    const points = filters.points;
    const maxSyn = filters.maxSynergies !== false;

    const cards = [];
    for (const sk of skills) {
      if (statusVal !== "all" && sk.display_status !== statusVal) continue;
      if (!matchesProcFilters(sk, filters)) continue;

      const name = resolveString(stringsMap, sk.name_key, sk.fallback_name || sk.id || "");
      const oldTt = sk.tooltip_old_key ? String(stringsMap[sk.tooltip_old_key] || "") : "";
      const newTt = sk.tooltip_new_key ? String(stringsMap[sk.tooltip_new_key] || "") : "";

      const baseRows = [];
      if (oldTt || newTt) {
        baseRows.push({
          label: tUi("skills.fact.tooltip_description", "In-game description"),
          old: oldTt,
          new: newTt,
          status: oldTt === newTt ? "same" : "changed",
        });
      }
      for (const f of sk.facts || []) {
        baseRows.push({
          label: factLabel(f, stringsMap),
          old: f.old_key ? resolveString(stringsMap, f.old_key, f.old || "") : String(f.old || ""),
          new: f.new_key ? resolveString(stringsMap, f.new_key, f.new || "") : String(f.new || ""),
          status: f.status === "unchanged" ? "same" : f.status,
        });
      }

      const procRows = (sk.proc_rows || []).map((r) => ({
        label: procLabel(r.key),
        old: r.old || "",
        new: r.new || "",
        status: r.status === "unchanged" ? "same" : r.status,
      }));
      const formulaRows = (sk.formula_rows || []).map((r) => ({
        label: r.label,
        old: r.old || "",
        new: r.new || "",
        status: r.status === "unchanged" ? "same" : r.status,
        old_note: r.old_note || "",
        new_note: r.new_note || "",
      }));
      const synRows = (sk.synergy_rows || []).map((r) => {
        const sName = resolveString(stringsMap, r.skill_key, r.fallback_skill || "");
        return {
          label: sName,
          old: r.old_syn_key ? resolveString(stringsMap, r.old_syn_key, "") : "",
          new: r.new_syn_key ? resolveString(stringsMap, r.new_syn_key, "") : "",
          status: r.status === "unchanged" ? "same" : r.status,
        };
      });

      const haystack = normalizeText([
        name,
        sk.id || "",
        ...[...baseRows, ...procRows, ...formulaRows, ...synRows].map((r) => `${r.label} ${r.old} ${r.new}`),
      ].join(" "));
      if (terms.length && !terms.every((t) => haystack.includes(t))) continue;

      const sections = [
        [tUi("skills.section.base_info", "Base skill information"), baseRows, true],
        [tUi("skills.section.procs", "Proc & hit triggers"), procRows, false],
        [tUi("skills.section.formulas", "Formulas"), formulaRows, false],
        [tUi("skills.section.synergies", "Synergies"), synRows, false],
      ].filter(([, rows, hasDmg]) => rows.length > 0 || (hasDmg && sk.damage));

      const sectionsHtml = sections.map(([secTitle, rows, isBase]) => {
        const rowsHtml = rows.map((row) => {
          const oCell = highlightComparison(row.old, row.new, "old", row.status);
          const nCell = highlightComparison(row.new, row.old, "new", row.status);
          const oNote = row.old_note ? `<div class="muted">${escapeHtml(row.old_note)}</div>` : "";
          const nNote = row.new_note ? `<div class="muted">${escapeHtml(row.new_note)}</div>` : "";
          return (
            `<div class="sp-row">`
            + `<span class="sp-cell is-${escapeHtml(row.status)}"><strong>${escapeHtml(row.label)}:</strong> ${oCell}${oNote}</span>`
            + `<span class="sp-cell is-${escapeHtml(row.status)}"><strong>${escapeHtml(row.label)}:</strong> ${nCell}${nNote}</span>`
            + `</div>`
          );
        }).join("");

        let dmgHtml = "";
        if (isBase && sk.damage) {
          const oldDmg = formatDamageSide(sk.damage.old, points, maxSyn, stringsMap);
          const newDmg = formatDamageSide(sk.damage.new, points, maxSyn, stringsMap);
          dmgHtml = (
            `<div class="sp-row" data-skill-damage>`
            + `<span class="sp-cell" data-damage-side="old"><strong>${escapeHtml(tUi("skills.damage_heading", "Skill table damage"))}:</strong> <span class="skill-damage-lines">${escapeHtml(oldDmg)}</span></span>`
            + `<span class="sp-cell" data-damage-side="new"><strong>${escapeHtml(tUi("skills.damage_heading", "Skill table damage"))}:</strong> <span class="skill-damage-lines">${escapeHtml(newDmg)}</span></span>`
            + `</div>`
          );
        }

        return `<div class="sp-sep">${escapeHtml(secTitle)}</div>${rowsHtml}${dmgHtml}`;
      }).join("");

      const badge = statusBadgeLabel(sk.display_status, newLabel);
      cards.push(
        `<div class="base-item-card item-index-card" id="${escapeHtml(sk.slug)}" data-skill-card data-status="${escapeHtml(sk.display_status)}">`
        + `<div class="sp-head"><div style="min-width:0;flex:1">`
        + `<span class="set-th-name">${escapeHtml(name)}</span>`
        + `<span class="set-th-meta">${escapeHtml(badge)}</span>`
        + `</div></div>`
        + `<div class="sp-sub"><span>${escapeHtml(oldLabel)}</span><span>${escapeHtml(newLabel)}</span></div>`
        + sectionsHtml
        + `</div>`
      );
    }

    rootEl.innerHTML = `<div class="family-items-grid">${cards.join("")}</div>`;
    return { visible: cards.length, total: skills.length };
  }

  // ── Header sticky offset + Legacy Explorer Fallback ───────────────────────

  function wireHeaderOffset(rootEl) {
    if (!rootEl || typeof document === "undefined" || typeof getComputedStyle !== "function") return;
    const header = document.querySelector(".masthead");
    const inlineBar = rootEl.querySelector(".skill-inline-bar");
    function updateOffset() {
      const sticky = header && ["sticky", "fixed"].includes(getComputedStyle(header).position);
      const mastHeight = sticky ? header.getBoundingClientRect().height : 0;
      const barSticky = inlineBar && ["sticky", "fixed"].includes(getComputedStyle(inlineBar).position);
      const barHeight = barSticky ? inlineBar.getBoundingClientRect().height + 16 : 0;
      rootEl.style.setProperty("--skill-bar-top", `${mastHeight + 8}px`);
      rootEl.style.setProperty("--skill-scroll-offset", `${mastHeight + barHeight + 16}px`);
    }
    updateOffset();
    if (typeof ResizeObserver === "function") {
      const ro = new ResizeObserver(updateOffset);
      if (header) ro.observe(header);
      if (inlineBar) ro.observe(inlineBar);
    }
  }

  function runLegacyExplorer(root) {
    if (!root) {
      const openClassicTarget = (id) => {
        if (!id) return;
        const el = document.getElementById(id);
        for (let node = el; node; node = node.parentElement) {
          if (node.tagName === "DETAILS") node.open = true;
        }
      };
      if (typeof document.querySelectorAll === "function") {
        document.querySelectorAll("[data-jump-target]").forEach((link) => {
          link.addEventListener("click", () => openClassicTarget(link.dataset.jumpTarget));
        });
      }
      if (typeof window.addEventListener === "function") {
        window.addEventListener("hashchange", () => openClassicTarget(decodeURIComponent((window.location || location).hash.slice(1))));
      }
      const locObj = window.location || (typeof location !== "undefined" ? location : { hash: "" });
      if (locObj.hash) openClassicTarget(decodeURIComponent(locObj.hash.slice(1)));
      return;
    }

    const search = root.querySelector("#skill-search");
    const status = root.querySelector("#skill-status");
    const procSplash = root.querySelector("#skill-proc-splash");
    const procStriking = root.querySelector("#skill-proc-striking");
    const procAttack = root.querySelector("#skill-proc-attack");
    const procKill = root.querySelector("#skill-proc-kill");
    const cards = [...root.querySelectorAll("[data-skill-card]")];
    const cardById = new Map(cards.filter((card) => card.id).map((card) => [card.id, card]));
    const jumpLinks = [...root.querySelectorAll("[data-jump-target]")];
    const skillGroups = [...root.querySelectorAll(".item-family-section, [data-skill-group]")];
    const toggleAllBtn = root.querySelector("#skill-toggle-all");
    const jumpPanel = root.querySelector(".jump-panel");
    const jumpCountEl = root.querySelector("#skill-jump-count");
    const isMobile = () => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(max-width: 640px)").matches;
    wireHeaderOffset(root);
    if (jumpPanel && isMobile()) jumpPanel.open = false;

    const loc = (typeof window !== "undefined" && window.location) || (typeof location !== "undefined" ? location : { search: "", href: "", hash: "" });
    const params = new URLSearchParams(loc.search || "");
    if (search) search.value = params.get("q") || "";
    const selected = params.get("status");
    if (status && [...status.options].some((option) => option.value === selected)) status.value = selected;
    if (procSplash) procSplash.checked = params.get("splash") === "1";
    if (procStriking) procStriking.checked = params.get("striking") === "1";
    if (procAttack) procAttack.checked = params.get("attack") === "1";
    if (procKill) procKill.checked = params.get("kill") === "1";

    function apply() {
      const mastSearch = document.querySelector("#mast-search-input");
      if (mastSearch && search) mastSearch.value = search.value;
      const terms = (search ? search.value : "").toLowerCase().trim().split(/\s+/).filter(Boolean);
      const statusVal = status ? status.value : "all";
      let visible = 0;
      for (const card of cards) {
        const haystack = (card.dataset.search || "").toLowerCase();
        card.hidden = !terms.every((term) => haystack.includes(term))
          || (statusVal !== "all" && statusVal !== card.dataset.status)
          || (procSplash?.checked && card.dataset.procSplash !== "1")
          || (procStriking?.checked && card.dataset.procStriking !== "1")
          || (procAttack?.checked && card.dataset.procAttack !== "1")
          || (procKill?.checked && card.dataset.procKill !== "1");
        if (!card.hidden) visible += 1;
      }
      for (const link of jumpLinks) {
        const targetCard = cardById.get(link.dataset.jumpTarget);
        if (targetCard) link.hidden = targetCard.hidden;
      }
      for (const group of skillGroups) {
        const groupCards = typeof group.querySelectorAll === "function" ? [...group.querySelectorAll("[data-skill-card]")] : [];
        const visibleInGroup = groupCards.filter((c) => !c.hidden).length;
        group.hidden = groupCards.length > 0 && visibleInGroup === 0;
      }
      if (jumpCountEl) jumpCountEl.textContent = String(visible);
      const resultsEl = root.querySelector("#skill-results");
      if (resultsEl) {
        resultsEl.textContent = tUi("skills.visible_count", "{visible} of {total} skills", {
          visible,
          total: cards.length,
        });
      }
      const emptyEl = root.querySelector("#skill-empty");
      if (emptyEl) emptyEl.hidden = visible !== 0;
    }

    search?.addEventListener("input", apply);
    status?.addEventListener("change", apply);
    procSplash?.addEventListener("change", apply);
    procStriking?.addEventListener("change", apply);
    procAttack?.addEventListener("change", apply);
    procKill?.addEventListener("change", apply);
    root.querySelector("#skill-reset-filters")?.addEventListener("click", () => {
      if (search) search.value = "";
      if (status) status.value = "all";
      if (procSplash) procSplash.checked = false;
      if (procStriking) procStriking.checked = false;
      if (procAttack) procAttack.checked = false;
      if (procKill) procKill.checked = false;
      apply();
    });
    if (toggleAllBtn) {
      toggleAllBtn.addEventListener("click", () => {
        const visibleDetails = cards.filter((c) => !c.hidden && c.tagName === "DETAILS");
        const allOpen = visibleDetails.length > 0 && visibleDetails.every((c) => c.open);
        for (const card of visibleDetails) card.open = !allOpen;
      });
    }
    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", apply);
    }
    apply();
  }

  // ── 3-Layer JSON Initialization ───────────────────────────────────────────

  async function initSkills() {
    if (typeof document === "undefined") return;
    const classesRoot = document.querySelector("#classes-root[data-skills-url]");
    const skillsRoot = document.querySelector("#skills-root[data-skills-url]");
    const activeRoot = classesRoot || skillsRoot;
    if (!activeRoot) {
      runLegacyExplorer(document.querySelector("[data-skill-explorer]"));
      return;
    }

    const dataUrl = activeRoot.dataset.skillsUrl;
    const stringsRoot = activeRoot.dataset.skillsStringsRoot || "";
    if (!dataUrl || typeof fetch !== "function") return;

    const loadLocaleStrings = createStringsLoader(stringsRoot);
    let payload = null;
    try {
      const resp = await fetch(dataUrl);
      if (!resp || !resp.ok) throw new Error(`HTTP ${resp ? resp.status : "error"}`);
      payload = await resp.json();
    } catch {
      return;
    }

    let currentStrings = await loadLocaleStrings(activeLocaleCode());
    let renderToken = 0;

    const loc = (typeof window !== "undefined" && window.location) || (typeof location !== "undefined" ? location : { search: "", href: "", hash: "" });
    const params = new URLSearchParams(loc.search || "");

    let applyRender = () => {};

    if (classesRoot) {
      const searchInput = document.querySelector("#classes-search");
      if (searchInput && params.get("q")) {
        searchInput.value = params.get("q") || "";
        const mast = document.querySelector("#mast-search-input");
        if (mast) mast.value = searchInput.value;
      }
      applyRender = () => {
        renderClassesIndex(classesRoot, payload, currentStrings, searchInput ? searchInput.value : "");
      };
      if (searchInput) searchInput.addEventListener("input", applyRender);
    } else if (skillsRoot) {
      const explorer = document.querySelector("[data-skill-explorer]") || document;
      wireHeaderOffset(explorer);
      const classId = skillsRoot.dataset.classId || "";
      const viewMode = skillsRoot.dataset.skillView || "compact";
      const oldLabel = skillsRoot.dataset.oldLabel || "Retail";
      const newLabel = skillsRoot.dataset.newLabel || "BKDiablo";
      const clsEntry = (payload.classes || []).find((c) => c.class_id === classId) || (payload.classes || [])[0] || { groups: [], skills: [] };

      const search = document.querySelector("#skill-search");
      const status = document.querySelector("#skill-status");
      const procSplash = document.querySelector("#skill-proc-splash");
      const procStriking = document.querySelector("#skill-proc-striking");
      const procAttack = document.querySelector("#skill-proc-attack");
      const procKill = document.querySelector("#skill-proc-kill");
      const resultsEl = document.querySelector("#skill-results");
      const emptyEl = document.querySelector("#skill-empty");
      const toggleAllBtn = document.querySelector("#skill-toggle-all");
      const resetBtn = document.querySelector("#skill-reset-filters");
      const damageControls = document.querySelector("[data-damage-controls]");
      const damagePoints = document.querySelector("#skill-damage-points");
      const maxSynergies = document.querySelector("#skill-max-synergies");

      if (search && params.get("q")) {
        search.value = params.get("q") || "";
        const mast = document.querySelector("#mast-search-input");
        if (mast) mast.value = search.value;
      }
      if (status && params.get("status")) status.value = params.get("status");
      if (procSplash) procSplash.checked = params.get("splash") === "1";
      if (procStriking) procStriking.checked = params.get("striking") === "1";
      if (procAttack) procAttack.checked = params.get("attack") === "1";
      if (procKill) procKill.checked = params.get("kill") === "1";

      if (damageControls) {
        damageControls.hidden = false;
        const savedPts = params.get("points");
        if (damagePoints && /^[1-9]\d?$/.test(savedPts || "")) damagePoints.value = savedPts;
        if (maxSynergies) maxSynergies.checked = params.get("synergies") !== "none";
      }

      const openState = new Map();

      function syncToggleLabel() {
        if (!toggleAllBtn || typeof skillsRoot.querySelectorAll !== "function") return;
        const details = [...skillsRoot.querySelectorAll("details[data-skill-card]")];
        const allOpen = details.length > 0 && details.every((d) => d.open);
        toggleAllBtn.textContent = allOpen
          ? tUi("skills.collapse_all", toggleAllBtn.dataset?.collapseLabel || "Collapse all")
          : tUi("skills.expand_all", toggleAllBtn.dataset?.expandLabel || "Expand all");
      }

      applyRender = () => {
        const filters = {
          query: search ? search.value : "",
          status: status ? status.value : "all",
          splash: Boolean(procSplash && procSplash.checked),
          striking: Boolean(procStriking && procStriking.checked),
          attack: Boolean(procAttack && procAttack.checked),
          kill: Boolean(procKill && procKill.checked),
          points: damagePoints ? damagePoints.valueAsNumber : NaN,
          maxSynergies: maxSynergies ? maxSynergies.checked : true,
        };
        const counts = viewMode === "cards"
          ? renderCardSkills(skillsRoot, clsEntry, currentStrings, filters, oldLabel, newLabel)
          : renderCompactSkills(skillsRoot, clsEntry, currentStrings, filters, openState);

        if (resultsEl) {
          resultsEl.textContent = tUi("skills.visible_count", "{visible} of {total} skills", counts);
        }
        if (emptyEl && viewMode === "cards") {
          emptyEl.hidden = counts.visible !== 0;
        }
        syncToggleLabel();
      };

      search?.addEventListener("input", applyRender);
      status?.addEventListener("change", applyRender);
      procSplash?.addEventListener("change", applyRender);
      procStriking?.addEventListener("change", applyRender);
      procAttack?.addEventListener("change", applyRender);
      procKill?.addEventListener("change", applyRender);
      damageControls?.addEventListener("input", applyRender);
      damageControls?.addEventListener("change", applyRender);

      toggleAllBtn?.addEventListener("click", () => {
        if (typeof skillsRoot.querySelectorAll !== "function") return;
        const details = [...skillsRoot.querySelectorAll("details[data-skill-card]")];
        const allOpen = details.length > 0 && details.every((d) => d.open);
        for (const d of details) {
          d.open = !allOpen;
          if (d.id) openState.set(d.id, d.open);
        }
        syncToggleLabel();
      });

      resetBtn?.addEventListener("click", () => {
        if (search) search.value = "";
        if (status) status.value = "all";
        if (procSplash) procSplash.checked = false;
        if (procStriking) procStriking.checked = false;
        if (procAttack) procAttack.checked = false;
        if (procKill) procKill.checked = false;
        if (damagePoints) damagePoints.value = "";
        if (maxSynergies) maxSynergies.checked = true;
        applyRender();
      });
    }

    applyRender();

    if (typeof document.addEventListener === "function") {
      document.addEventListener("wiki:localechange", async (event) => {
        const nextLocale = (event && event.detail && event.detail.locale) || activeLocaleCode();
        const myToken = ++renderToken;
        const nextStrings = await loadLocaleStrings(nextLocale);
        if (myToken !== renderToken) return;
        currentStrings = nextStrings;
        applyRender();
      });
    }
  }

  if (typeof window !== "undefined") {
    window.WikiSkills = {
      initSkills,
      renderClassesIndex,
      renderCompactSkills,
      renderCardSkills,
      formatDamageSide,
    };
  }

  const hasClientRoots = typeof document !== "undefined"
    && typeof document.querySelector === "function"
    && (document.querySelector("#classes-root[data-skills-url]") || document.querySelector("#skills-root[data-skills-url]"));

  if (!hasClientRoots) {
    if (typeof document !== "undefined" && typeof document.querySelector === "function") {
      runLegacyExplorer(document.querySelector("[data-skill-explorer]"));
    }
  } else if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initSkills);
  } else {
    initSkills();
  }
})();
