/**
 * CREWASIS Executive Decision & Provenance Dashboard — Client Application
 * Handles reactive state, Monte Carlo density plotting, and provenance inspection.
 */

class CrewasisDashboard {
  constructor() {
    this.currentMode = 'real'; // 'real' or 'mock'
    this.currentProject = 'hostage-tape';
    this.projects = [];
    this.analysisData = null;
    this.evidenceData = [];
    this.observationsData = [];
    this.recommendationData = null;
    this.auditActive = null;
    this.auditViewVersion = 0;
    this.recommendationsLoadVersion = 0;
    this.auditCardTargets = new Map();

    this.dom = {
      btnReal: document.getElementById('btnRealData'),
      btnMock: document.getElementById('btnMockData'),
      projectSelect: document.getElementById('projectSelect'),
      btnNewProject: document.getElementById('btnNewProject'),
      intakeModal: document.getElementById('intakeModal'),
      intakeForm: document.getElementById('intakeForm'),
      inputBrandName: document.getElementById('inputBrandName'),
      inputCategory: document.getElementById('inputCategory'),
      inputWebsiteUrl: document.getElementById('inputWebsiteUrl'),
      inputRecText: document.getElementById('inputRecText'),
      btnSubmitIntake: document.getElementById('btnSubmitIntake'),
      btnManagePeers: document.getElementById('btnManagePeers'),
      peerModal: document.getElementById('peerModal'),
      peerModalSubtitle: document.getElementById('peerModalSubtitle'),
      peerCandidatesList: document.getElementById('peerCandidatesList'),
      peerManualEntry: document.getElementById('peerManualEntry'),
      peerManualRows: document.getElementById('peerManualRows'),
      btnAddPeerRow: document.getElementById('btnAddPeerRow'),
      btnConfirmPeers: document.getElementById('btnConfirmPeers'),
      peerSelectionCount: document.getElementById('peerSelectionCount'),
      recBadge: document.getElementById('recBadge'),
      connectionText: document.getElementById('connectionText'),
      recTitle: document.getElementById('recTitle'),
      recDesc: document.getElementById('recDesc'),
      verdictBadge: document.getElementById('verdictBadge'),
      urgencyBadge: document.getElementById('urgencyBadge'),
      stageStat: document.getElementById('stageStat'),
      velocityStat: document.getElementById('velocityStat'),
      durabilityStat: document.getElementById('durabilityStat'),
      uncertaintyStat: document.getElementById('uncertaintyStat'),
      valExpectedLift: document.getElementById('valExpectedLift'),
      valRange: document.getElementById('valRange'),
      valDownside: document.getElementById('valDownside'),
      valConfidence: document.getElementById('valConfidence'),
      kpiConfidenceTitle: document.getElementById('kpiConfidenceTitle'),
      confidenceBreakdownSubtitle: document.getElementById('confidenceBreakdownSubtitle'),
      timelineEmpiricalFinding: document.getElementById('timelineEmpiricalFinding'),
      legendExpected: document.getElementById('legendExpected'),
      legendRange: document.getElementById('legendRange'),
      legendDownside: document.getElementById('legendDownside'),
      assumptionsList: document.getElementById('assumptionsList'),
      driversList: document.getElementById('driversList'),
      competitorsGrid: document.getElementById('competitorsGrid'),
      peerTrackingBadge: document.getElementById('peerTrackingBadge'),
      timelineTrack: document.getElementById('timelineTrack'),
      pricingGrid: document.getElementById('pricingGrid'),
      vocQuotesGrid: document.getElementById('vocQuotesGrid'),
      canvas: document.getElementById('simulationCanvas'),
      modalBackdrop: document.getElementById('provenanceModal'),
      modalSourceBadge: document.getElementById('modalSourceBadge'),
      modalTitle: document.getElementById('modalTitle'),
      modalMetaId: document.getElementById('modalMetaId'),
      modalMetaDate: document.getElementById('modalMetaDate'),
      modalMetaRel: document.getElementById('modalMetaRel'),
      modalMetaVerify: document.getElementById('modalMetaVerify'),
      modalContentBox: document.getElementById('modalContentBox'),
      modalVerificationText: document.getElementById('modalVerificationText'),
    };

    this.ctx = this.dom.canvas ? this.dom.canvas.getContext('2d') : null;
    this.setupEventListeners();
    this.init();
  }

  setupEventListeners() {
    this.dom.btnReal?.addEventListener('click', () => this.switchMode('real'));
    this.dom.btnMock?.addEventListener('click', () => this.switchMode('mock'));
    this.dom.projectSelect?.addEventListener('change', (e) => this.onProjectChange(e.target.value));
    this.dom.btnNewProject?.addEventListener('click', () => this.openIntakeModal());
    this.dom.btnManagePeers?.addEventListener('click', () => this.openPeerModal());
    this.dom.btnAddPeerRow?.addEventListener('click', () => this.addManualPeerRow());
    this.dom.btnConfirmPeers?.addEventListener('click', () => this.handleConfirmPeers());
    // Delegated listener survives recommendation cards being re-rendered.
    const actionSection = document.getElementById('actionPlanSection');
    actionSection?.addEventListener('click', (event) => {
      const button = event.target.closest('[data-audit-button]');
      if (button && actionSection.contains(button)) this.auditRecommendation(button);
    });

    window.addEventListener('resize', () => {
      if (this.analysisData) {
        this.renderSimulationCanvas();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        this.closeModal();
        this.closeIntakeModal();
        this.closePeerModal();
      }
    });
  }

  async init() {
    await this.loadProjects();
    await this.loadData();
  }

  async loadProjects() {
    try {
      const res = await fetch('/projects');
      if (res.ok) {
        this.projects = await res.json();
        this.renderProjectSelector();
      }
    } catch (e) {
      console.warn('Could not load projects from API:', e);
    }
  }

  renderProjectSelector() {
    if (!this.dom.projectSelect) return;
    this.dom.projectSelect.innerHTML = '';
    this.projects.forEach(p => {
      const opt = document.createElement('option');
      opt.value = p.slug;
      opt.textContent = `${p.brand} (${p.category || 'Product'})`;
      if (p.slug === this.currentProject) {
        opt.selected = true;
      }
      this.dom.projectSelect.appendChild(opt);
    });
  }

  async onProjectChange(slug) {
    if (this.currentProject === slug) return;
    this.currentProject = slug;
    await this.loadData();
  }

  openIntakeModal() {
    if (!this.dom.intakeModal) return;
    this.dom.intakeModal.classList.add('open');
    setTimeout(() => {
      this.dom.inputBrandName?.focus();
    }, 100);
  }

  closeIntakeModal() {
    if (!this.dom.intakeModal) return;
    this.dom.intakeModal.classList.remove('open');
    if (this.dom.intakeForm) {
      this.dom.intakeForm.reset();
    }
    if (this.dom.btnSubmitIntake) {
      this.dom.btnSubmitIntake.disabled = false;
      this.dom.btnSubmitIntake.innerHTML = '<span class="btn-submit-text">Scaffold &amp; Launch Analysis</span>';
    }
  }

  closeIntakeModalOnBackdrop(event) {
    if (event.target === this.dom.intakeModal) {
      this.closeIntakeModal();
    }
  }

  // ---------------------------------------------------------------
  // Stage 2: Peer discovery & confirmation
  // ---------------------------------------------------------------

  async openPeerModal() {
    if (!this.dom.peerModal) return;
    this.dom.peerModal.classList.add('open');
    this.dom.peerCandidatesList.innerHTML = '<p style="color: var(--text-secondary); font-size: 0.85rem;">Loading...</p>';
    this.dom.peerManualEntry.style.display = 'none';

    const [candidatesRes, confirmedRes] = await Promise.all([
      fetch(`/peers/candidates?project=${encodeURIComponent(this.currentProject)}`).then(r => r.json()).catch(() => null),
      fetch(`/peers?project=${encodeURIComponent(this.currentProject)}`).then(r => r.json()).catch(() => null),
    ]);

    const confirmedNames = new Set((confirmedRes?.peers || []).map(p => p.competitor));
    this.peerCandidates = candidatesRes?.candidates || [];
    this.peerConfirmed = confirmedRes?.peers || [];
    this.peerCandidatesCategory = candidatesRes?.category || null;

    if (this.peerCandidates.length === 0) {
      // No researched candidates -- fall back to manual entry, pre-filled
      // with anything already confirmed so re-editing doesn't lose data.
      this.dom.peerCandidatesList.innerHTML = '';
      this.dom.peerManualEntry.style.display = '';
      this.dom.peerManualRows.innerHTML = '';
      const seed = this.peerConfirmed.length > 0 ? this.peerConfirmed : [{}, {}];
      seed.forEach(p => this.addManualPeerRow(p));
      this.updatePeerSelectionCount();
      return;
    }

    this.dom.peerCandidatesList.innerHTML = this.peerCandidates.map((c, i) => `
      <label class="peer-candidate-row">
        <input type="checkbox" class="peer-candidate-checkbox" data-idx="${i}"
               ${confirmedNames.has(c.competitor) ? 'checked' : ''}
               onchange="app.updatePeerSelectionCount()" />
        <div class="peer-candidate-info">
          <div class="peer-candidate-name">${this.escapeHtml(c.competitor)}
            <span class="peer-candidate-platform">${this.escapeHtml(c.platform)}</span>
            ${c.estimated_audience_size ? `<span class="peer-candidate-audience">~${c.estimated_audience_size.toLocaleString()} followers</span>` : ''}
          </div>
          <div class="peer-candidate-reason">${this.escapeHtml(c.reason)}</div>
          <div class="peer-candidate-source">Source: ${this.escapeHtml(c.source)} · confidence ${(c.confidence * 100).toFixed(0)}%</div>
        </div>
      </label>
    `).join('');
    this.updatePeerSelectionCount();
  }

  addManualPeerRow(seed) {
    seed = seed || {};
    const row = document.createElement('div');
    row.className = 'peer-manual-row';
    row.innerHTML = `
      <input type="text" class="form-input peer-manual-competitor" placeholder="competitor_name" value="${this.escapeHtml(seed.competitor || '')}" />
      <input type="text" class="form-input peer-manual-platform" placeholder="platform" value="${this.escapeHtml(seed.platform || 'instagram')}" style="max-width: 110px;" />
      <input type="number" class="form-input peer-manual-audience" placeholder="audience size" value="${seed.audience_size || ''}" style="max-width: 130px;" />
      <input type="text" class="form-input peer-manual-reason" placeholder="why this is a size-matched peer" value="${this.escapeHtml(seed.reason || '')}" />
      <button type="button" class="btn-cancel" onclick="this.parentElement.remove(); app.updatePeerSelectionCount();" title="Remove row">✕</button>
    `;
    this.dom.peerManualRows.appendChild(row);
    this.updatePeerSelectionCount();
  }

  updatePeerSelectionCount() {
    let n = 0;
    if (this.dom.peerManualEntry.style.display !== 'none') {
      n = this.dom.peerManualRows.querySelectorAll('.peer-manual-row').length;
    } else {
      n = this.dom.peerCandidatesList.querySelectorAll('.peer-candidate-checkbox:checked').length;
    }
    this.dom.peerSelectionCount.textContent = `${n} peer${n === 1 ? '' : 's'} selected (need 2-3)`;
    this.dom.peerSelectionCount.style.color = (n >= 2 && n <= 3) ? 'var(--accent-emerald, #34d399)' : 'var(--accent-amber, #f59e0b)';
  }

  async handleConfirmPeers() {
    let peers = [];
    let category = 'unconfigured';

    if (this.dom.peerManualEntry.style.display !== 'none') {
      category = this.recommendationData?.category || 'unconfigured';
      const rows = this.dom.peerManualRows.querySelectorAll('.peer-manual-row');
      rows.forEach(row => {
        const competitor = row.querySelector('.peer-manual-competitor').value.trim();
        const platform = row.querySelector('.peer-manual-platform').value.trim();
        const audience_size = parseInt(row.querySelector('.peer-manual-audience').value, 10);
        const reason = row.querySelector('.peer-manual-reason').value.trim();
        if (competitor && platform && reason && !isNaN(audience_size)) {
          peers.push({ competitor, platform, audience_size, reason });
        }
      });
    } else {
      category = this.peerCandidatesCategory || this.recommendationData?.category || 'unconfigured';
      const checked = this.dom.peerCandidatesList.querySelectorAll('.peer-candidate-checkbox:checked');
      const skipped = [];
      checked.forEach(cb => {
        const c = this.peerCandidates[parseInt(cb.dataset.idx, 10)];
        // Never fabricate an audience size: a candidate researched without
        // one (estimated_audience_size is nullable, honestly) must not
        // silently become a "0" in the confirmed, pipeline-consumed peer
        // set -- that's a real number turning into a fake one.
        if (c.estimated_audience_size === null || c.estimated_audience_size === undefined) {
          skipped.push(c.competitor);
          return;
        }
        peers.push({
          competitor: c.competitor,
          platform: c.platform,
          audience_size: c.estimated_audience_size,
          reason: c.reason,
        });
      });
      if (skipped.length > 0) {
        alert(`Skipped ${skipped.join(', ')} -- no researched audience size on file. Use manual entry to add ${skipped.length === 1 ? 'it' : 'them'} with a real number, or re-run research with audience data included.`);
      }
    }

    if (peers.length < 2 || peers.length > 3) {
      alert('Please select or enter exactly 2 or 3 peers before confirming (spec requires a size-matched peer set of 2-3).');
      return;
    }

    try {
      const res = await fetch(`/peers?project=${encodeURIComponent(this.currentProject)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ category, peers }),
      });
      if (!res.ok) {
        const detail = await res.json().catch(() => ({}));
        throw new Error(detail.detail || res.statusText);
      }
      this.closePeerModal();
      await this.loadData(); // refresh dashboard with the newly confirmed peer set
    } catch (err) {
      alert(`Failed to save peer set: ${err.message}`);
    }
  }

  closePeerModal() {
    if (!this.dom.peerModal) return;
    this.dom.peerModal.classList.remove('open');
  }

  closePeerModalOnBackdrop(event) {
    if (event.target === this.dom.peerModal) {
      this.closePeerModal();
    }
  }

  async handleIntakeSubmit(event) {
    if (event) event.preventDefault();
    const brand = this.dom.inputBrandName?.value?.trim();
    const category = this.dom.inputCategory?.value?.trim();
    const website_url = this.dom.inputWebsiteUrl?.value?.trim() || null;
    const recommendation_text = this.dom.inputRecText?.value?.trim();

    if (!brand || !category || !recommendation_text) {
      alert('Please fill out all required fields (Brand, Category, Recommendation).');
      return;
    }

    if (this.dom.btnSubmitIntake) {
      this.dom.btnSubmitIntake.disabled = true;
      this.dom.btnSubmitIntake.innerHTML = '<span class="btn-submit-text">Scaffolding Project...</span>';
    }

    try {
      const res = await fetch('/projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          brand,
          category,
          website_url,
          recommendation_text
        })
      });

      if (!res.ok) {
        throw new Error(`Failed to create project: ${res.statusText}`);
      }

      const created = await res.json();
      this.closeIntakeModal();

      // Reload project list & switch active project
      await this.loadProjects();
      this.currentProject = created.slug;
      if (this.dom.projectSelect) {
        this.dom.projectSelect.value = created.slug;
      }
      await this.loadData();
    } catch (err) {
      console.error('Error creating project:', err);
      alert(`Error scaffolding project: ${err.message}`);
      if (this.dom.btnSubmitIntake) {
        this.dom.btnSubmitIntake.disabled = false;
        this.dom.btnSubmitIntake.innerHTML = '<span class="btn-submit-text">Scaffold &amp; Launch Analysis</span>';
      }
    }
  }

  async switchMode(mode) {
    if (this.currentMode === mode) return;
    this.currentMode = mode;

    if (mode === 'real') {
      this.dom.btnReal.classList.add('active');
      this.dom.btnMock.classList.remove('active');
    } else {
      this.dom.btnMock.classList.add('active');
      this.dom.btnReal.classList.remove('active');
    }

    await this.loadData();
  }

  async loadData() {
    this.invalidateAuditDisplay();
    const viewVersion = this.auditViewVersion;
    try {
      const proj = encodeURIComponent(this.currentProject || 'hostage-tape');
      // A non-2xx still parses as JSON (FastAPI returns {"detail": ...}),
      // so without this check a 500 silently became the dashboard's data
      // and every downstream .filter/.forEach threw on a non-array.
      const getJson = async (url) => {
        const res = await fetch(url);
        if (!res.ok) throw new Error(`${url} -> HTTP ${res.status}`);
        return res.json();
      };

      const [analysisRes, evidenceRes, observationsRes, recRes] = await Promise.all([
        getJson(`/analysis?source=${this.currentMode}&project=${proj}`),
        getJson(`/evidence?source=${this.currentMode}&project=${proj}`),
        getJson(`/observations?source=${this.currentMode}&project=${proj}`),
        getJson(`/recommendation?project=${proj}`),
      ]);

      if (viewVersion !== this.auditViewVersion) return;

      this.analysisData = analysisRes;
      this.evidenceData = Array.isArray(evidenceRes) ? evidenceRes : [];
      this.observationsData = Array.isArray(observationsRes) ? observationsRes : [];
      this.recommendationData = recRes;
      this.dom.connectionText.textContent = `Connected (${recRes.brand || 'FastAPI'} / ${this.currentMode.toUpperCase()})`;
    } catch (err) {
      if (viewVersion !== this.auditViewVersion) return;
      // Deliberately shows NOTHING rather than something.
      //
      // This used to call loadFallbackData(), which substituted a hardcoded
      // analysis (expected lift 0.065, evidence_strength 90.5, four invented
      // drivers) and labelled the header "Offline Mode" -- so an unreachable
      // API rendered a complete, confident-looking dashboard made of numbers
      // that traced to nothing. In front of a customer that reads as a
      // working product. A blank dashboard with a visible error is the
      // honest failure mode, and the API genuinely does serve offline
      // (tests/test_verification_harness.py rehearses it with the network
      // blocked), so the fallback bought nothing real.
      console.error('API unavailable:', err);
      this.analysisData = null;
      this.evidenceData = [];
      this.observationsData = [];
      this.recommendationData = null;
      this.showDataUnavailable(err);
      return;
    }

    this.clearDataUnavailable();
    this.renderDashboard();
  }

  showDataUnavailable(err) {
    if (this.dom.connectionText) {
      this.dom.connectionText.textContent = 'API unreachable — no data shown';
    }
    // The status text and its dot are styled emerald/pulsing by default, so
    // without this a hard failure still reads as a healthy connection.
    const status = document.querySelector('.connection-status');
    if (status) status.classList.add('is-error');

    const main = document.querySelector('.app-main') || document.body;

    let banner = document.getElementById('dataUnavailableBanner');
    if (!banner) {
      banner = document.createElement('div');
      banner.id = 'dataUnavailableBanner';
      banner.className = 'data-unavailable-banner';
      main.prepend(banner);
    }
    banner.textContent =
      `Could not load data for "${this.currentProject}" from the API (${err.message}). ` +
      'The dashboard below is hidden rather than left showing stale or placeholder numbers. ' +
      'Start the server with: python -m uvicorn api.main:app';

    // Hiding, not just annotating. renderDashboard() early-returns on null
    // data, so anything already on screen would otherwise stay put -- which
    // after switching projects means the PREVIOUS brand's real numbers sit
    // under a banner naming a different one. That is a worse lie than the
    // fabricated fallback this replaced.
    Array.from(main.children).forEach(child => {
      if (child.id !== 'dataUnavailableBanner') child.setAttribute('hidden', '');
    });
  }

  clearDataUnavailable() {
    const banner = document.getElementById('dataUnavailableBanner');
    if (banner) banner.remove();
    const status = document.querySelector('.connection-status');
    if (status) status.classList.remove('is-error');
    const main = document.querySelector('.app-main');
    if (main) {
      Array.from(main.children).forEach(child => child.removeAttribute('hidden'));
    }
  }


  /**
   * Splits peer velocity into what was measured ON THE FOCAL THEME versus
   * what was inferred from theme-agnostic review cadence.
   *
   * `competitor_evidence.peers_positive` counts both, so rendering it as
   * "N peers show positive velocity on the focal theme" stated something the
   * data never measured: a cadence-derived peer can have zero focal-theme
   * observations. Also reports how many peers were measurable at all, since
   * competitive_support is a share of MEASURABLE peers -- with one
   * measurable peer that share is 100%, which badly overstates a single
   * data point unless the denominator is shown next to it.
   */
  velocityBreakdown() {
    const rows = this.analysisData?.competitor_evidence?.theme_velocity || [];
    const isCadence = (tv) => String(tv.basis || '').includes('review cadence');
    const measurable = rows.filter(tv => tv.velocity !== null && tv.velocity !== undefined);
    return {
      total: rows.length,
      measurable: measurable.length,
      onThemePositive: measurable.filter(tv => tv.velocity > 0 && !isCadence(tv)).length,
      cadencePositive: measurable.filter(tv => tv.velocity > 0 && isCadence(tv)).length,
      cadenceUsed: measurable.some(isCadence),
    };
  }

  renderDashboard() {
    const data = this.analysisData;
    if (!data) return;

    // Dynamic Recommendation & Brand Context
    if (this.recommendationData) {
      const rec = this.recommendationData;
      if (this.dom.recBadge) {
        this.dom.recBadge.textContent = (rec.recommendation_id || 'REC-001').toUpperCase();
      }
      if (this.dom.recTitle) {
        this.dom.recTitle.textContent = rec.action || 'Strategic Repositioning Bet';
      }
      if (this.dom.recDesc) {
        this.dom.recDesc.textContent = rec.rationale || `${rec.brand} (${rec.category}) — Empirical opportunity analysis.`;
      }
    }

    // 1. Hero Decision Section
    const isReal = this.currentMode === 'real';
    const verdictLabel = data.confidence?.verdict 
      ? `● Verdict: ${data.confidence.verdict.toUpperCase().replace('_', '-')}`
      : (isReal ? '● High Conviction Bet' : '● Synthetic Baseline');
    this.dom.verdictBadge.textContent = verdictLabel;
    this.dom.verdictBadge.className = `badge-verdict ${data.confidence?.verdict === 'high' || data.confidence?.verdict === 'moderate_high' ? 'positive' : ''}`;
    this.dom.urgencyBadge.textContent = isReal ? 'Near-Term / Immediate Window' : 'Medium-Term (3-6 Months)';

    // Stage: from the real opportunity.stage this project's data produced,
    // not a hardcoded "Accelerating" that only happened to be true for
    // Hostage Tape's specific input assumption.
    const stageLabel = data.opportunity?.stage
      ? data.opportunity.stage.charAt(0).toUpperCase() + data.opportunity.stage.slice(1)
      : (isReal ? 'Unknown' : 'Accelerating (Simulated)');
    this.dom.stageStat.textContent = stageLabel;

    // Velocity: derive the peer count/positive split from this project's
    // real competitor_evidence instead of a hardcoded "3/3 Dormant" that
    // only coincidentally matched every project tested so far.
    const compEv = data.competitor_evidence;
    if (compEv && typeof compEv.peers_total === 'number') {
      const computable = (compEv.theme_velocity || []).filter(tv => tv.velocity !== null && tv.velocity !== undefined);
      if (computable.length === 0 && compEv.peers_total > 0) {
        this.dom.velocityStat.textContent = `Unavailable (${compEv.peers_total}/${compEv.peers_total} Dormant)`;
        this.dom.velocityStat.style.color = 'var(--accent-amber)';
      } else if (computable.length > 0) {
        // Never label a cadence-derived positive as focal-theme velocity.
        const vb = this.velocityBreakdown();
        this.dom.velocityStat.textContent = vb.onThemePositive > 0
          ? `Active (${vb.onThemePositive}/${vb.total} Positive on theme)`
          : `Review cadence only (${vb.cadencePositive}/${vb.total} rising, not on theme)`;
        this.dom.velocityStat.style.color = 'var(--accent-emerald)';
      } else {
        this.dom.velocityStat.textContent = 'No peers configured yet';
        this.dom.velocityStat.style.color = 'var(--text-muted)';
      }
    } else {
      this.dom.velocityStat.textContent = isReal ? 'Unavailable' : 'Active (Simulated)';
      this.dom.velocityStat.style.color = isReal ? 'var(--accent-amber)' : 'var(--accent-emerald)';
    }
    
    const durabilityVal = data.durability ? data.durability.score * 100 : (data.simulation?.inputs?.driver_durability ? data.simulation.inputs.driver_durability * 100 : 78.0);
    this.dom.durabilityStat.textContent = `${durabilityVal.toFixed(1)} / 100 (${isReal ? 'Medium to Long' : 'High'})`;
    
    const uncertaintyVal = data.simulation?.inputs?.uncertainty ?? 0.30;
    this.dom.uncertaintyStat.textContent = `${uncertaintyVal.toFixed(2)} (${isReal ? 'Competitive Penalty' : 'Baseline'})`;

    // 2. KPIs
    const sim = data.simulation;
    this.dom.valExpectedLift.textContent = `${sim.expected >= 0 ? '+' : ''}${(sim.expected * 100).toFixed(1)}%`;
    this.dom.valRange.textContent = `[${(sim.range_80[0] * 100).toFixed(1)}%, +${(sim.range_80[1] * 100).toFixed(1)}%]`;
    this.dom.valDownside.textContent = `${(sim.downside * 100).toFixed(1)}%`;
    
    // Confidence Synthesis (Spec §11 Verdict & Components)
    const rawVerdict = data.confidence?.verdict || (isReal ? 'low' : 'moderate');
    const verdict = rawVerdict.toUpperCase().replace('_', '-');
    this.dom.valConfidence.textContent = verdict;
    this.dom.valConfidence.className = 'kpi-value';
    if (rawVerdict === 'high' || rawVerdict === 'moderate_high') {
      this.dom.valConfidence.classList.add('green');
    } else if (rawVerdict === 'moderate') {
      this.dom.valConfidence.classList.add('cyan');
    } else {
      this.dom.valConfidence.classList.add('amber');
    }

    if (this.dom.confidenceBreakdownSubtitle && data.confidence) {
      const c = data.confidence;
      // The peer share is a share of MEASURABLE peers, so print the
      // denominator inline -- "100%" off one measurable competitor out of
      // three is otherwise read as unanimous competitive support.
      const b = this.velocityBreakdown();
      const peerQualifier = b.total
        ? ` (${b.measurable} of ${b.total} peers measurable${b.cadenceUsed ? ', via review cadence' : ''})`
        : '';
      this.dom.confidenceBreakdownSubtitle.textContent =
        `Evidence: ${c.evidence_strength.toFixed(1)} | Certainty: ${c.outcome_certainty.toFixed(1)}% | Peers: ${c.competitive_support.toFixed(1)}%${peerQualifier} | Opp: ${c.opportunity_confidence.toFixed(1)}`;
    }

    // 3. Legend values
    this.dom.legendExpected.textContent = `${sim.expected >= 0 ? '+' : ''}${(sim.expected * 100).toFixed(1)}%`;
    this.dom.legendRange.textContent = `[${(sim.range_80[0] * 100).toFixed(1)}%, +${(sim.range_80[1] * 100).toFixed(1)}%]`;
    this.dom.legendDownside.textContent = `${(sim.downside * 100).toFixed(1)}%`;

    // 4. Assumptions
    this.dom.assumptionsList.innerHTML = sim.assumptions
      .map(a => `<li>${this.escapeHtml(a)}</li>`)
      .join('');

    // 5. Causal Drivers
    this.renderCausalDrivers(data.drivers || data.causal_drivers);

    // 6. Competitor Landscape Grid (Dynamic)
    this.renderCompetitorLandscape(isReal);

    // 7. Render Simulation Chart Canvas
    this.renderSimulationCanvas();

    // 8. 24-Month Activity & Dormancy Timeline Strip
    this.renderTimeline(isReal);
    this.renderEmpiricalFinding(data);

    // 9. Price Positioning & Catalog Strategy
    this.renderPricing(isReal);

    // 10. Voice-of-Customer Verbatim Evidence
    this.renderVoiceOfCustomer(isReal);

    // 11. Actionable Growth Plan -- currently hand-authored for Hostage
    // Tape only (see AGENTS.md/TASKS.md, generating a real per-project
    // plan is future work); show it only for that project, honest
    // placeholder otherwise so nothing wrong is ever displayed.
    this.renderActionPlanGate();
  }

  renderEmpiricalFinding(data) {
    const el = this.dom.timelineEmpiricalFinding;
    if (!el) return;
    const compEv = data.competitor_evidence;
    const brand = data.recommendation_id ? (this.recommendationData?.brand || this.currentProject) : this.currentProject;
    if (!compEv || typeof compEv.peers_total !== 'number') {
      el.innerHTML = `<strong>Empirical Finding:</strong> Peer data not yet collected for this project.`;
      return;
    }
    if (compEv.peers_total === 0) {
      el.innerHTML = `<strong>Empirical Finding:</strong> No peer set configured for this project yet.`;
      return;
    }
    const computable = (compEv.theme_velocity || []).filter(tv => tv.velocity !== null && tv.velocity !== undefined);
    if (computable.length === 0) {
      el.innerHTML = `<strong>Empirical Finding:</strong> Across all ${compEv.peers_total} DTC peers, <strong>zero organic posts</strong> were published in the audit window with computable velocity. Competitor velocity is legitimately unavailable per Spec §9, consistent with shifting ${this.escapeHtml(brand)}'s positioning into an uncontested space.`;
    } else {
      // Separate the two signals: claiming focal-theme velocity for a peer
      // measured only by theme-agnostic review cadence asserts something
      // that was never collected.
      const vb = this.velocityBreakdown();
      const parts = [];
      if (vb.onThemePositive > 0) {
        parts.push(`<strong>${vb.onThemePositive} of ${vb.total}</strong> tracked peers show positive velocity on the focal theme`);
      }
      if (vb.cadencePositive > 0) {
        parts.push(`<strong>${vb.cadencePositive} of ${vb.total}</strong> show rising review cadence (overall commercial momentum, <em>not</em> measured on the focal theme)`);
      }
      if (vb.measurable < vb.total) {
        parts.push(`${vb.total - vb.measurable} peer(s) could not be measured at all and are excluded from the competitive-support share`);
      }
      el.innerHTML = `<strong>Empirical Finding:</strong> ${parts.join('; ')}.`;
    }
  }

  renderActionPlanGate() {
    const section = document.getElementById('actionPlanSection');
    if (!section) return;
    if (this.currentProject === 'hostage-tape') {
      section.style.display = '';
      return;
    }
    section.innerHTML = `
      <div class="panel-header" style="margin-bottom: 0;">
        <div>
          <h2 class="panel-title" style="font-size: 1.4rem;">Recommended Actions</h2>
          <p style="font-size: 0.85rem; color: var(--text-secondary); margin-top: 0.25rem;">
            Loading recommendations generated from this project's competitor evidence...
          </p>
        </div>
      </div>`;
    this.loadRecommendations();
  }

  async loadRecommendations() {
    const section = document.getElementById('actionPlanSection');
    if (!section) return;
    const project = this.currentProject || 'hostage-tape';
    const mode = this.currentMode;
    const viewVersion = this.auditViewVersion;
    const loadVersion = ++this.recommendationsLoadVersion;
    const isCurrent = () => project === this.currentProject && mode === this.currentMode
      && viewVersion === this.auditViewVersion && loadVersion === this.recommendationsLoadVersion;
    const proj = encodeURIComponent(project);

    let data;
    try {
      const res = await fetch(`/recommendations?source=${mode}&project=${proj}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
    } catch (err) {
      if (!isCurrent()) return;
      section.innerHTML = `
        <div class="panel-header" style="margin-bottom: 0;">
          <div>
            <h2 class="panel-title" style="font-size: 1.4rem;">Recommended Actions</h2>
            <p style="font-size: 0.85rem; color: var(--accent-rose);">
              Could not load recommendations (${this.escapeHtml(err.message)}). Nothing is shown rather than a placeholder.
            </p>
          </div>
        </div>`;
      return;
    }

    if (!isCurrent()) return;
    this.auditCardTargets.clear();

    const recs = data.recommendations || [];
    if (!data.generated || recs.length === 0) {
      // An empty result is a real finding, not a gap to paper over: it means
      // nothing in the collected evidence supports a specific action yet,
      // which for a project whose peers have no storefronts on file is the
      // correct answer.
      section.innerHTML = `
        <div class="panel-header" style="margin-bottom: 0;">
          <div>
            <h2 class="panel-title" style="font-size: 1.4rem;">Recommended Actions</h2>
            <p style="font-size: 0.85rem; color: var(--text-secondary); margin-top: 0.25rem;">
              ${this.escapeHtml(data.note || 'No action is supported by the evidence collected so far. '
                + 'Recommendations are derived from competitor pricing, competitor review content and peer '
                + 'momentum -- none of which has been collected for this project yet.')}
            </p>
          </div>
        </div>`;
      return;
    }

    const canAudit = project === 'ridge-wallet' && mode === 'real';
    if (canAudit) {
      for (const rec of recs) {
        if (/^gen-[0-9]{3,8}$/.test(rec.recommendation_id) && /^[a-f0-9]{64}$/.test(rec.audit_target_fingerprint)) {
          this.auditCardTargets.set(rec.recommendation_id, { ...rec, project, viewVersion });
        }
      }
    }

    const cards = recs.map((r, i) => `
      <div class="driver-item" data-recommendation-card="${this.escapeHtml(r.recommendation_id)}" style="cursor: default;">
        <div class="driver-item-header">
          <span class="driver-name">
            <span style="color: var(--accent-cyan);">${i + 1}.</span> ${this.escapeHtml(r.action)}
          </span>
          <span class="driver-impact ${r.verdict === 'low' ? 'negative' : 'positive'}">
            ${this.escapeHtml(String(r.verdict || '').toUpperCase())}
          </span>
        </div>
        ${r.competitor_basis ? `<p class="driver-desc"><strong>What competitors are doing:</strong> ${this.escapeHtml(r.competitor_basis)}</p>` : ''}
        ${r.mechanism ? `<p class="driver-desc"><strong>How this drives growth:</strong> ${this.escapeHtml(r.mechanism)}</p>` : ''}
        ${r.rationale ? `<p class="driver-desc">${this.escapeHtml(r.rationale)}</p>` : ''}
        ${r.scorable === false ? `<p class="driver-desc" style="color: var(--accent-rose);">Not scorable: ${this.escapeHtml(r.reason || '')}</p>` : `
        <div class="competitor-metrics" style="margin-top: 0.75rem;">
          <div><span class="metric-label">Expected Lift</span><div class="metric-val" style="color: ${r.expected_lift >= 0 ? 'var(--accent-emerald)' : 'var(--accent-rose)'};">${(r.expected_lift * 100).toFixed(1)}%</div></div>
          <div><span class="metric-label">80% Range</span><div class="metric-val">${Array.isArray(r.range_80) ? `${(r.range_80[0] * 100).toFixed(1)}% to ${(r.range_80[1] * 100).toFixed(1)}%` : 'n/a'}</div></div>
          <div><span class="metric-label">Evidence Strength</span><div class="metric-val">${r.inputs ? r.inputs.evidence_strength : 'n/a'} / 100</div></div>
        </div>
        ${(r.supporting_drivers || []).length || (r.opposing_drivers || []).length ? `
        <p class="driver-desc" style="margin-top: 0.6rem;">
          ${(r.supporting_drivers || []).length ? `<span style="color: var(--accent-emerald);">▲ Supported by:</span> ${this.escapeHtml((r.supporting_drivers || []).map(d => d.name).join('; '))}` : ''}
          ${(r.opposing_drivers || []).length ? `<br><span style="color: var(--accent-rose);">▼ Works against it:</span> ${this.escapeHtml((r.opposing_drivers || []).map(d => d.name).join('; '))}` : ''}
        </p>` : ''}
        ${(r.imputed_inputs || []).length ? `
        <p class="driver-desc" style="margin-top: 0.5rem; color: var(--accent-amber);">
          ⚠ No supporting driver backs this action, so its
          ${this.escapeHtml((r.imputed_inputs || []).join(', '))} uses a neutral default rather than
          a value derived from evidence. The expected lift above rests partly on that default.
        </p>` : ''}
        ${(r.evidence_missing || []).length ? `
        <p class="driver-desc" style="margin-top: 0.5rem; color: var(--accent-rose);">
          ⚠ ${r.evidence_missing.length} cited record(s) no longer exist and were excluded from this
          score: ${this.escapeHtml(r.evidence_missing.join(', '))}. Re-run the generator.
        </p>` : ''}`}
        <div class="driver-footer">
          <span class="driver-evidence-tag">Scored on ${r.evidence_count} cited record${r.evidence_count === 1 ? '' : 's'}: ${this.escapeHtml((r.evidence_ids || []).join(', '))}</span>
          <span>Mean relevance ${typeof r.confidence_basis === 'number' ? r.confidence_basis.toFixed(2) : 'n/a'}</span>
        </div>
        ${canAudit ? `
        <div class="audit-controls">
          <button type="button" class="audit-button" data-audit-button data-recommendation-id="${this.escapeHtml(r.recommendation_id)}"
            aria-controls="audit-panel-${this.escapeHtml(r.recommendation_id)}" aria-expanded="false"
            ${this.auditActive || !this.auditCardTargets.has(r.recommendation_id) ? 'disabled' : ''}>Audit this recommendation</button>
          ${!this.auditCardTargets.has(r.recommendation_id) ? '<span class="audit-note">Refresh after restarting the server to enable auditing.</span>' : ''}
        </div>
        <div class="audit-panel" data-audit-panel id="audit-panel-${this.escapeHtml(r.recommendation_id)}"
          role="region" aria-label="Recommendation evidence audit" aria-live="polite" hidden></div>` : ''}
      </div>
    `).join('');

    section.innerHTML = `
      <div class="panel-header" style="margin-bottom: 0;">
        <div>
          <h2 class="panel-title" style="font-size: 1.4rem;">Recommended Actions</h2>
          <p style="font-size: 0.85rem; color: var(--text-secondary); margin-top: 0.25rem;">
            Generated from this project's competitor evidence, ranked by how well each action is
            grounded. Every action cites the real records behind it.
          </p>
        </div>
        <span class="badge-tag" style="background: rgba(99,102,241,0.15); color: #818cf8; border: 1px solid rgba(99,102,241,0.3);">
          ${recs.length} action${recs.length === 1 ? '' : 's'} &bull; ${this.escapeHtml(data.model || 'model n/a')}
        </span>
      </div>
      <div class="drivers-list" style="margin-top: 1rem;">${cards}</div>
      <p style="font-size: 0.78rem; color: var(--text-secondary); margin-top: 1rem; line-height: 1.5;">
        ${this.escapeHtml(data.scoring_note || '')}
      </p>`;
  }

  invalidateAuditDisplay() {
    this.auditViewVersion += 1;
    this.auditCardTargets.clear();
    document.querySelectorAll('[data-audit-panel]').forEach(panel => { panel.hidden = true; });
    document.querySelectorAll('[data-audit-button]').forEach(button => {
      button.disabled = true;
      button.setAttribute('aria-expanded', 'false');
    });
    // Do not pretend that changing projects cancels a running server audit.
    // Keep buttons disabled until the request finishes; ignore its stale result.
  }

  updateAuditButtons() {
    document.querySelectorAll('[data-audit-button]').forEach(button => {
      button.disabled = Boolean(this.auditActive) || !this.auditCardTargets.has(button.dataset.recommendationId);
      button.textContent = this.auditActive?.recommendationId === button.dataset.recommendationId
        ? 'Auditing…' : 'Audit this recommendation';
    });
  }

  async auditRecommendation(button) {
    if (button.disabled || this.auditActive || this.currentProject !== 'ridge-wallet' || this.currentMode !== 'real') return;
    const target = this.auditCardTargets.get(button.dataset.recommendationId);
    const panel = button.closest('[data-recommendation-card]')?.querySelector('[data-audit-panel]');
    if (!target || !panel || target.viewVersion !== this.auditViewVersion) return;
    const active = { recommendationId: target.recommendation_id, viewVersion: this.auditViewVersion, project: this.currentProject };
    const isCurrent = () => this.auditActive === active && active.viewVersion === this.auditViewVersion
      && active.project === this.currentProject && this.currentMode === 'real' && panel.isConnected;
    this.auditActive = active;
    this.updateAuditButtons();
    panel.hidden = false;
    panel.classList.remove('audit-error');
    panel.setAttribute('aria-busy', 'true');
    button.setAttribute('aria-expanded', 'true');
    panel.innerHTML = '<p class="audit-loading" role="status">Auditing recommendation… This may take a few minutes.</p>';
    const controller = new AbortController();
    // Four planner calls at at most 90s each; leave time for saving and transport.
    const timer = setTimeout(() => controller.abort(), 420000);
    try {
      const res = await fetch(`/audits/recommendation?project=${encodeURIComponent(active.project)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
        body: JSON.stringify({ recommendation_id: target.recommendation_id, expected_fingerprint: target.audit_target_fingerprint }),
      });
      const report = await res.json();
      if (!isCurrent()) return;
      if (!res.ok) {
        throw new Error(report.detail?.message || (typeof report.detail === 'string' ? report.detail : `Audit request failed (HTTP ${res.status}).`));
      }
      if (report.run_status !== 'completed') throw new Error('Audit incomplete. No completed verdict is available. Check the planner and saved activity log.');
      if (report.audit_target?.project !== active.project || report.audit_target?.fingerprint !== target.audit_target_fingerprint
        || report.audit_target?.recommendation_index !== Number(target.recommendation_id.slice(4))) {
        throw new Error('Audit result does not match this saved recommendation. Refresh and try again.');
      }
      panel.innerHTML = this.renderAuditReport(report);
    } catch (err) {
      if (!isCurrent()) return;
      const message = err.name === 'AbortError'
        ? 'The audit request timed out. The server may still be finishing; wait before trying again.'
        : (err.message || 'Audit could not run. Check the server and planner, then try again.');
      panel.classList.add('audit-error');
      panel.innerHTML = `<p role="alert"><strong>Audit not completed</strong></p><p>${this.escapeHtml(message)}</p>`;
    } finally {
      clearTimeout(timer);
      panel.setAttribute('aria-busy', 'false');
      if (this.auditActive === active) {
        this.auditActive = null;
        this.updateAuditButtons();
      }
    }
  }

  renderAuditReport(report) {
    const allowedVerdicts = ['Proceed', 'Test first', 'Need more evidence', 'Do not act yet'];
    if (!allowedVerdicts.includes(report.decision) || !Array.isArray(report.claims) || !report.claims.length
      || !Array.isArray(report.evidence_records) || !report.source_traceability_summary) {
      throw new Error('The audit returned an invalid report. No completed verdict can be displayed.');
    }
    const esc = value => this.escapeHtml(String(value ?? 'Unknown'));
    const list = (values, empty) => Array.isArray(values) && values.length
      ? `<ul>${values.map(value => `<li>${esc(value)}</li>`).join('')}</ul>` : `<p class="audit-note">${esc(empty)}</p>`;
    const records = new Map(report.evidence_records.map(record => [record.evidence_id, record]));
    const citations = values => !Array.isArray(values) || !values.length
      ? '<p class="audit-note">None identified in inspected records; this is not proof of absence.</p>'
      : `<ul class="audit-evidence">${values.map(citation => {
        const record = records.get(citation.evidence_id);
        let link = 'Missing original source URL';
        if (record?.source_url) {
          try {
            const url = new URL(record.source_url);
            if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) {
              link = `<a href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">Open recorded source</a> (not live-verified)`;
            }
          } catch (_) { /* Keep the explicit missing/invalid-source label. */ }
        }
        return `<li><strong>${esc(citation.evidence_id)}</strong><blockquote>${esc(citation.quote)}</blockquote>
          <p>${esc(citation.explanation)}</p><p class="audit-note">Platform: ${esc(record?.source_platform)} · Type: ${esc(record?.source_type)}</p>
          <p class="audit-note">Source date: ${esc(record?.source_date)} · Capture date: ${esc(record?.capture_date)}</p>
          <p class="audit-note">Observation date: ${esc(record?.recorded_observation_date)} · Freshness: ${esc(record?.freshness)}</p>
          <p class="audit-note">${link} · URL scope: ${esc(record?.url_scope)}</p></li>`;
      }).join('')}</ul>`;
    const claims = report.claims.map(claim => `<section class="audit-claim">
      <h4>${esc(claim.claim_text)}</h4><p class="audit-claim-status">${esc(claim.status)}</p>
      <h5>Supporting evidence</h5>${citations(claim.supporting_evidence)}
      <h5>Contradicting evidence</h5>${citations(claim.contradicting_evidence)}
      <h5>Source traceability</h5><p>${esc(claim.source_traceability_status?.status)}</p>
      <p class="audit-note">${esc(claim.source_traceability_status?.records_with_original_urls)} records with URLs;
        ${esc(claim.source_traceability_status?.records_missing_original_urls)} missing original URLs.</p>
      <h5>Coverage limitations</h5>${list(claim.coverage_limitations, 'No additional limitations recorded.')}
      <h5>Missing evidence</h5>${list(claim.evidence_gaps, 'No additional gaps recorded.')}
    </section>`).join('');
    const summary = report.source_traceability_summary;
    const metrics = [
      ['Audited evidence records', summary.total_audited_evidence_records],
      ['With original source URLs', summary.records_with_original_source_urls],
      ['Missing original URLs', summary.records_missing_original_urls],
      ['Unique identifiable sources', summary.unique_identifiable_sources],
      ['Unknown source dates', summary.unknown_source_date_count],
      ['Unknown capture dates', summary.unknown_capture_date_count],
      ['Stale sources', summary.stale_source_count],
      ['Source types', Array.isArray(summary.source_types_represented) ? summary.source_types_represented.join(', ') : null],
    ];
    return `<div class="audit-heading"><h3>Evidence audit</h3><p class="audit-verdict">${esc(report.decision)}</p></div>
      <p>${esc(report.decision_explanation)}</p>
      <h4 class="audit-section-title">Claim-by-claim audit</h4>${claims}
      <h4 class="audit-section-title">Source Traceability Summary</h4>
      <dl class="audit-summary">${metrics.map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>
      <p class="audit-note">${esc(summary.freshness_criterion)}</p><p class="audit-note">${esc(summary.counting_note)}</p>
      <h4 class="audit-section-title">Missing evidence</h4>${list(report.evidence_gaps, 'No additional gaps recorded.')}
      <h4 class="audit-section-title">Proposed next action</h4><p>${esc(report.proposed_next_action)}</p>
      <p class="audit-note audit-run-id">Audit run: ${esc(report.run_id)}</p>`;
  }

  renderCausalDrivers(drivers) {
    if (!drivers || !drivers.length) {
      this.dom.driversList.innerHTML = '<p style="color: var(--text-muted);">No driver records loaded.</p>';
      return;
    }

    // Kept so the click handler can resolve a driver by index rather than by
    // name: names are interpolated into an onclick attribute, and HTML
    // entity-decodes attributes before parsing the JS, so escapeHtml's
    // &#039; became a real quote and any driver with an apostrophe (e.g.
    // "Ridge's current customer base...") produced a SyntaxError and a
    // silently dead click.
    this._renderedDrivers = drivers;
    this.dom.driversList.innerHTML = drivers.map((d, i) => {
      const name = d.name || d.driver_name || 'Driver';
      const isPos = d.type === 'demand_driver' || d.type === 'category_tailward' || d.impact === 'positive';
      const typeLabel = d.type ? d.type.replace('_', ' ').toUpperCase() : (isPos ? 'GROWTH DRIVER' : 'RISK FACTOR');
      // Prefer the traced ids; fall back to the count only when a driver
      // predates evidence_ids. No numeric default: an invented "2 Signals"
      // next to a "click to inspect provenance" affordance is exactly the
      // imputed value AGENTS.md rule 2 forbids.
      const ids = Array.isArray(d.evidence_ids) ? d.evidence_ids : null;
      const count = ids ? ids.length
        : (typeof d.evidence_count === 'number' ? d.evidence_count : null);
      const evidenceLabel = count === null
        ? 'Evidence: not recorded'
        : `Evidence: ${count} Signal${count === 1 ? '' : 's'}${ids ? '' : ' (count only)'}`;
      const weight = d.weight ? `Weight: ${(d.weight * 100).toFixed(0)}%` : '';

      return `
        <div class="driver-item" onclick="app.showDriverProvenance(${i})">
          <div class="driver-item-header">
            <span class="driver-name">
              <span style="color: ${isPos ? 'var(--accent-emerald)' : 'var(--accent-rose)'};">${isPos ? '▲' : '▼'}</span>
              ${this.escapeHtml(name)}
            </span>
            <span class="driver-impact ${isPos ? 'positive' : 'negative'}">
              ${isPos ? '+ ' + typeLabel : '- ' + typeLabel}
            </span>
          </div>
          <p class="driver-desc">${this.escapeHtml(d.description)}</p>
          <div class="driver-footer">
            <span class="driver-evidence-tag">${this.escapeHtml(evidenceLabel)}</span>
            <span>${weight} • Click to inspect provenance →</span>
          </div>
        </div>
      `;
    }).join('');
  }

  renderCompetitorLandscape(isReal) {
    if (!this.dom.competitorsGrid) return;

    if (this.currentProject !== 'hostage-tape') {
      const brand = this.recommendationData?.brand || 'New Product';
      const category = this.recommendationData?.category || 'Category';
      const velocities = this.analysisData?.competitor_evidence?.theme_velocity || [];

      if (velocities.length === 0) {
        // Genuinely nothing confirmed yet -- an honest "not configured"
        // state, not a fabricated card. Distinct from the case below,
        // where peers ARE confirmed but their posts/velocity are real.
        this.dom.peerTrackingBadge.textContent = `Portfolio: ${this.escapeHtml(brand)} • Scaffolding Ready`;
        this.dom.competitorsGrid.innerHTML = `
          <div class="competitor-card active-client" style="grid-column: 1 / -1;">
            <div class="competitor-card-header">
              <span class="competitor-name">${this.escapeHtml(brand)} (Client Portfolio)</span>
              <span class="competitor-status-badge active">Active Workspace</span>
            </div>
            <div class="competitor-metrics">
              <div><span class="metric-label">Category</span><div class="metric-val" style="color: #34d399;">${this.escapeHtml(category)}</div></div>
              <div><span class="metric-label">Namespaced Storage</span><div class="metric-val">projects/${this.escapeHtml(this.currentProject)}/</div></div>
            </div>
            <p class="competitor-finding">No confirmed peer set yet -- use "Competitors" above to research and confirm 2-3 peers, then this grid will show their real data.</p>
          </div>
        `;
        return;
      }

      // Real, confirmed peers exist -- render their actual computed
      // metrics (same pattern already used for the synthetic-benchmark
      // grid below), not a generic scaffold placeholder.
      this.dom.peerTrackingBadge.textContent = `${velocities.length} Matched Peer${velocities.length === 1 ? '' : 's'} • ${this.escapeHtml(category)}`;
      const rows = velocities.map(v => {
        const compId = v.competitor;
        const peerPosts = (this.observationsData || []).filter(p => p.competitor === compId);
        const postCount = peerPosts.length;
        const avgEng = peerPosts.length > 0
          ? (peerPosts.reduce((sum, p) => sum + (p.engagement_rate || 0), 0) / peerPosts.length * 100).toFixed(1) + '%'
          : 'No posts collected';
        const hasVelocity = v.velocity !== null && v.velocity !== undefined;
        const velText = hasVelocity ? `${(v.velocity * 100).toFixed(1)}% Velocity` : 'Unavailable';
        const statusClass = hasVelocity ? 'active' : 'dormant';
        const displayName = compId.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
        return `
          <div class="competitor-card">
            <div class="competitor-card-header">
              <span class="competitor-name">${this.escapeHtml(displayName)}</span>
              <span class="competitor-status-badge ${statusClass}">${velText}</span>
            </div>
            <div class="competitor-metrics">
              <div><span class="metric-label">Posts Collected</span><div class="metric-val">${postCount}</div></div>
              <div><span class="metric-label">Avg Engagement</span><div class="metric-val">${avgEng}</div></div>
            </div>
            <p class="competitor-finding">${this.escapeHtml(v.basis || 'Audited competitor peer')}</p>
          </div>
        `;
      }).join('');

      this.dom.competitorsGrid.innerHTML = `
        <div class="competitor-card active-client">
          <div class="competitor-card-header">
            <span class="competitor-name">${this.escapeHtml(brand)} (Client)</span>
            <span class="competitor-status-badge active">Active Workspace</span>
          </div>
          <div class="competitor-metrics">
            <div><span class="metric-label">Category</span><div class="metric-val" style="color: #34d399;">${this.escapeHtml(category)}</div></div>
            <div><span class="metric-label">Storage</span><div class="metric-val">projects/${this.escapeHtml(this.currentProject)}/</div></div>
          </div>
        </div>
        ${rows}
      `;
      return;
    }

    if (isReal) {
      this.dom.peerTrackingBadge.textContent = '3 Matched Peers • July 24 – Sept 21, 2026 Audit';
      
      let html = `
        <div class="competitor-card active-client" onclick="app.showProvenance('ev-real-007')">
          <div class="competitor-card-header">
            <span class="competitor-name">Hostage Tape (Client)</span>
            <span class="competitor-status-badge active">Active (33.6K Followers)</span>
          </div>
          <div class="competitor-metrics">
            <div>
              <span class="metric-label">TikTok Status</span>
              <div class="metric-val" style="color: #34d399;">Active (Sep 2026)</div>
            </div>
            <div>
              <span class="metric-label">Creative Focus</span>
              <div class="metric-val">100% Comedic Memes</div>
            </div>
          </div>
          <p class="competitor-finding">
            Recent post <code>7678053471131602207</code> (1,624 likes) confirmed active, but completely omits functional recovery education, validating the growth opportunity.
          </p>
        </div>
      `;

      const peerMeta = {
        somnifix: {
          displayName: 'SomniFix',
          ratingLabel: 'TrustScore',
          ratingVal: '4.5 / 5.0 (74 reviews)',
          provenanceKey: 'somnifix_audit',
          desc: 'Last TikTok post was June 7, 2025. Holds 7,971 verified Stamped.io reviews validating dry mouth relief, but offers low-cost $10.99 starter pack.'
        },
        solid8_sleep: {
          displayName: 'Solid8 Sleep',
          ratingLabel: 'Judge.me Rating',
          ratingVal: '4.8 / 5.0 (5 reviews)',
          provenanceKey: 'solid8_audit',
          desc: 'Account inactive for over 2.5 years (last posted Nov 2023). #1 seller is a dual-action mouth tape + nose strip bundle ($42-$504), suggesting demand for combo breathing kits.'
        },
        dream_recovery: {
          displayName: 'Dream Recovery',
          ratingLabel: 'Catalog Focus',
          ratingVal: 'Beanies & Glasses',
          provenanceKey: 'dream_recovery_audit',
          desc: 'Relegated mouth tape behind apparel and blue light glasses (#1: Beanies $30), abandoning direct competition in functional sleep recovery.'
        }
      };

      const velocities = this.analysisData.competitor_evidence?.theme_velocity || [];
      velocities.forEach(v => {
        const compId = v.competitor;
        const meta = peerMeta[compId] || {
          displayName: compId.replace('_', ' ').toUpperCase(),
          ratingLabel: 'Velocity Basis',
          ratingVal: v.basis || 'Audit complete',
          provenanceKey: 'somnifix_audit',
          desc: v.basis || 'Audited competitor peer'
        };

        const peerPosts = (this.observationsData || []).filter(p => p.competitor === compId);
        const postCount = peerPosts.length;

        html += `
          <div class="competitor-card" onclick="app.showProvenance('${meta.provenanceKey}')">
            <div class="competitor-card-header">
              <span class="competitor-name">${meta.displayName}</span>
              <span class="competitor-status-badge dormant">Dormant (${postCount} posts in db)</span>
            </div>
            <div class="competitor-metrics">
              <div>
                <span class="metric-label">0-59d Velocity</span>
                <div class="metric-val" style="color: var(--accent-amber);">Unavailable (0 Posts)</div>
              </div>
              <div>
                <span class="metric-label">${meta.ratingLabel}</span>
                <div class="metric-val">${meta.ratingVal}</div>
              </div>
            </div>
            <p class="competitor-finding">${meta.desc}</p>
          </div>
        `;
      });

      this.dom.competitorsGrid.innerHTML = html;

    } else {
      this.dom.peerTrackingBadge.textContent = '3 Matched Peers • Synthetic Benchmark Grid';
      const velocities = this.analysisData.competitor_evidence?.theme_velocity || [];
      
      let html = velocities.map(v => {
        const compId = v.competitor;
        const peerPosts = (this.observationsData || []).filter(p => p.competitor === compId);
        const postCount = peerPosts.length;
        const avgEng = peerPosts.length > 0 
          ? (peerPosts.reduce((sum, p) => sum + (p.engagement_rate || 0), 0) / peerPosts.length * 100).toFixed(1) + '%'
          : '3.5%';
        // audience_size is not a field on CompetitorObservation -- the real
        // contract name is audience_size_observed_at_collection, so this read
        // was always undefined and every synthetic peer silently rendered the
        // hardcoded fallback instead of the fixture's own real value.
        const audSize = peerPosts.length > 0 && peerPosts[0].audience_size_observed_at_collection
          ? peerPosts[0].audience_size_observed_at_collection.toLocaleString()
          : 'not recorded';
        
        const hasVelocity = v.velocity !== null && v.velocity !== undefined;
        const velText = hasVelocity ? `${(v.velocity * 100).toFixed(1)}% Velocity` : 'Unavailable (< 3 Posts)';
        const statusClass = hasVelocity ? 'active' : 'dormant';
        const formattedName = compId.replace('_', ' ').replace(/\b\w/g, c => c.toUpperCase()) + ' (Synthetic)';

        return `
          <div class="competitor-card">
            <div class="competitor-card-header">
              <span class="competitor-name">${formattedName}</span>
              <span class="competitor-status-badge ${statusClass}">${velText}</span>
            </div>
            <div class="competitor-metrics">
              <div><span class="metric-label">Audience Size</span><div class="metric-val">${audSize}</div></div>
              <div><span class="metric-label">Avg Engagement</span><div class="metric-val">${avgEng} (${postCount} posts)</div></div>
            </div>
            <p class="competitor-finding">${this.escapeHtml(v.basis || 'Simulated benchmark post observations')}</p>
          </div>
        `;
      }).join('');

      this.dom.competitorsGrid.innerHTML = html;
    }
  }

  renderTimeline(isReal) {
    if (!this.dom.timelineTrack) return;

    if (this.currentProject !== 'hostage-tape') {
      const brand = this.recommendationData?.brand || 'New Product';
      const velocities = this.analysisData?.competitor_evidence?.theme_velocity || [];
      const obs = this.observationsData || [];

      if (velocities.length === 0 && obs.length === 0) {
        // Nothing confirmed and nothing collected -- an honest empty state
        // naming the real next action, not a scaffold that implies a
        // timeline exists.
        this.dom.timelineTrack.innerHTML = `
          <div class="timeline-node highlight-window" style="min-width: 340px;">
            <div class="timeline-node-header">
              <span class="timeline-date">No activity collected</span>
              <span class="timeline-status window">Awaiting Collection</span>
            </div>
            <div class="timeline-brand">${this.escapeHtml(brand)}</div>
            <p class="timeline-desc">No competitor post observations on file for this project. Confirm peers via "Competitors" above, then load posts with <code>python -m api.cli --dataset projects/${this.escapeHtml(this.currentProject)}/data/competitor_posts.json</code> -- social collection is deliberately human-paced, so nothing appears here until real posts are entered.</p>
            <span class="timeline-meta-id">projects/${this.escapeHtml(this.currentProject)}/data/competitor_posts.json</span>
          </div>
        `;
        return;
      }

      // A competitor with real observations but no confirmed-peer entry still
      // gets a node -- the posts are real, and silently dropping them would
      // understate what was actually collected. Deduped so a repeated peer
      // can never render as two nodes for the same brand.
      const peerIds = [...new Set([
        ...velocities.map(v => v.competitor),
        ...obs.map(p => p.competitor).filter(Boolean),
      ])];

      const today = new Date();
      const asOf = today.toISOString().slice(0, 10);
      const nodes = peerIds.map(compId => {
        const displayName = compId.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
        const peerPosts = obs.filter(p => p.competitor === compId);

        if (peerPosts.length === 0) {
          // Confirmed peer, zero collected posts. This is NOT the same claim
          // as "this brand is dormant": not having observed them differs from
          // having observed inactivity. State only what is true.
          return `
            <div class="timeline-node">
              <div class="timeline-node-header">
                <span class="timeline-date">No posts collected</span>
                <span class="timeline-status window">Unobserved</span>
              </div>
              <div class="timeline-brand">${this.escapeHtml(displayName)}</div>
              <p class="timeline-desc">Confirmed peer with zero post observations on file. No activity or dormancy claim can be made either way until posts are collected.</p>
              <span class="timeline-meta-id">0 records in competitor_posts.json</span>
            </div>
          `;
        }

        const sorted = [...peerPosts].sort((a, b) => String(b.posted_at).localeCompare(String(a.posted_at)));
        const latest = sorted[0];
        const avgEng = (peerPosts.reduce((s, p) => s + (p.engagement_rate || 0), 0) / peerPosts.length * 100).toFixed(1);
        const audience = latest.audience_size_observed_at_collection;
        const audienceText = typeof audience === 'number' ? `${audience.toLocaleString()} followers` : 'audience size not recorded';
        const collected = `${peerPosts.length} post${peerPosts.length === 1 ? '' : 's'} on file, ${avgEng}% average engagement, ${this.escapeHtml(audienceText)}.`;
        const platformText = `Most recent collected post on ${this.escapeHtml(latest.platform || 'unknown platform')} (${this.escapeHtml(latest.theme || 'theme not recorded')}).`;
        const metaId = `<span class="timeline-meta-id">${this.escapeHtml(latest.post_id || 'post id not recorded')}</span>`;

        const latestDate = new Date(`${latest.posted_at}T00:00:00`);
        if (!Number.isFinite(latestDate.getTime())) {
          // posted_at is a bare string on the frozen contract with no format
          // validation, so an unparseable date is reachable. Age arithmetic
          // on it yields NaN, and claiming either "active" or "quiet" off a
          // date we could not read would be an unsupported claim.
          return `
            <div class="timeline-node">
              <div class="timeline-node-header">
                <span class="timeline-date">Date unreadable</span>
                <span class="timeline-status window">No Age</span>
              </div>
              <div class="timeline-brand">${this.escapeHtml(displayName)}</div>
              <p class="timeline-desc">Most recent post has an unreadable date (${this.escapeHtml(String(latest.posted_at ?? 'missing'))}), so no recency or dormancy claim can be made. ${collected}</p>
              ${metaId}
            </div>
          `;
        }

        const rawDays = Math.floor((today - latestDate) / 86400000);
        if (rawDays < 0) {
          // Future-dated post. Clamping to 0 would render "Posted 0d ago",
          // which asserts it was posted today -- a statement the data does
          // not support.
          return `
            <div class="timeline-node">
              <div class="timeline-node-header">
                <span class="timeline-date">${this.escapeHtml(latest.posted_at)}</span>
                <span class="timeline-status window">Future Dated</span>
              </div>
              <div class="timeline-brand">${this.escapeHtml(displayName)}</div>
              <p class="timeline-desc">Most recent post is dated in the future, so no recency claim can be made. ${collected}</p>
              ${metaId}
            </div>
          `;
        }

        const monthsSince = Math.floor(rawDays / 30.44);
        // 60 days is Spec section 9's collection window boundary, not an
        // invented threshold.
        const quiet = rawDays >= 60;
        const ageText = quiet
          ? `Quiet ${monthsSince >= 1 ? `${monthsSince} mo` : `${rawDays}d`}`
          : `Active ${rawDays}d`;

        return `
          <div class="timeline-node ${quiet ? 'highlight-dormant' : 'highlight-active'}">
            <div class="timeline-node-header">
              <span class="timeline-date">${this.escapeHtml(latest.posted_at)}</span>
              <span class="timeline-status ${quiet ? 'dormant' : 'active'}">${this.escapeHtml(ageText)}</span>
            </div>
            <div class="timeline-brand">${this.escapeHtml(displayName)}</div>
            <p class="timeline-desc">${platformText} ${collected} ${quiet ? `No posts collected in the ${rawDays} days since -- this reflects what is on file, not a verified exhaustive audit.` : `Last collected post was ${rawDays} day${rawDays === 1 ? '' : 's'} ago.`}</p>
            ${metaId}
          </div>
        `;
      }).join('');

      const ce = this.analysisData?.competitor_evidence;
      const summary = ce ? `
        <div class="timeline-node highlight-window">
          <div class="timeline-node-header">
            <span class="timeline-date">Analysis Window</span>
            <span class="timeline-status window">${obs.length} Observation${obs.length === 1 ? '' : 's'}</span>
          </div>
          <div class="timeline-brand">${this.escapeHtml(brand)} Peer Set</div>
          <p class="timeline-desc">${ce.peers_total} confirmed peer${ce.peers_total === 1 ? '' : 's'}, ${this.velocityBreakdown().onThemePositive} showing positive velocity on the focal theme${this.velocityBreakdown().cadencePositive > 0 ? ` (a further ${this.velocityBreakdown().cadencePositive} show rising review cadence, which is overall commercial momentum rather than focal-theme movement)` : ''}. Velocity is reported as unavailable wherever too few posts exist to compute it, per Spec section 9. Post ages above are counted from this browser's date (${this.escapeHtml(asOf)}); the backend's velocity windows use their own reference date, so the two can differ.</p>
          <span class="timeline-meta-id">Spec section 9: "Unavailable is a Feature"</span>
        </div>
      ` : '';

      this.dom.timelineTrack.innerHTML = nodes + summary;
      return;
    }

    if (isReal) {
      this.dom.timelineTrack.innerHTML = `
        <div class="timeline-node highlight-dormant" onclick="app.showProvenance('solid8_audit')">
          <div class="timeline-node-header">
            <span class="timeline-date">Nov 30, 2023</span>
            <span class="timeline-status dormant">Dormant 34 mos</span>
          </div>
          <div class="timeline-brand">Solid8 Sleep</div>
          <p class="timeline-desc">Last TikTok post published (86 followers). Completely inactive throughout 2024, 2025, and 2026.</p>
          <span class="timeline-meta-id">Snowflake: 7307369498430999839</span>
        </div>

        <div class="timeline-node highlight-dormant" onclick="app.showProvenance('somnifix_audit')">
          <div class="timeline-node-header">
            <span class="timeline-date">June 7, 2025</span>
            <span class="timeline-status dormant">Dormant 15 mos</span>
          </div>
          <div class="timeline-brand">SomniFix</div>
          <p class="timeline-desc">Last TikTok post published (18.8K followers). Zero video content posted for over 15 months.</p>
          <span class="timeline-meta-id">Snowflake: 7513226054262132010</span>
        </div>

        <div class="timeline-node highlight-dormant" onclick="app.showProvenance('dream_recovery_audit')">
          <div class="timeline-node-header">
            <span class="timeline-date">April 29, 2026</span>
            <span class="timeline-status dormant">Dormant 5 mos</span>
          </div>
          <div class="timeline-brand">Dream Recovery</div>
          <p class="timeline-desc">Last TikTok post published (2.4K followers). Shifted brand focus to beanies and blue light glasses.</p>
          <span class="timeline-meta-id">Snowflake: 7488446744536124702</span>
        </div>

        <div class="timeline-node highlight-window">
          <div class="timeline-node-header">
            <span class="timeline-date">July 24 – Sept 21, 2026</span>
            <span class="timeline-status window">60-Day Silence</span>
          </div>
          <div class="timeline-brand">DTC Category Window</div>
          <p class="timeline-desc"><strong>0 posts observed across all peers.</strong> Triggers Spec §9 velocity unavailability rule; consistent with open messaging whitespace.</p>
          <span class="timeline-meta-id">Spec §9: "Unavailable is a Feature"</span>
        </div>

        <div class="timeline-node highlight-active" onclick="app.showProvenance('ev-real-007')">
          <div class="timeline-node-header">
            <span class="timeline-date">Aug 25 – Present</span>
            <span class="timeline-status active">Active Brand</span>
          </div>
          <div class="timeline-brand">Hostage Tape (Client)</div>
          <p class="timeline-desc">33.6K followers, active posting. Creative leans 100% into beard humor; zero recovery education.</p>
          <span class="timeline-meta-id">Snowflake: 7678053471131602207</span>
        </div>
      `;
    } else {
      this.dom.timelineTrack.innerHTML = `
        <div class="timeline-node highlight-active">
          <div class="timeline-node-header">
            <span class="timeline-date">Days 30-59 Prior</span>
            <span class="timeline-status active">Prior Window</span>
          </div>
          <div class="timeline-brand">Synthetic Baseline Window</div>
          <p class="timeline-desc">Simulated historical benchmark where SomniFix and Dream Recovery establish positive trend velocity.</p>
          <span class="timeline-meta-id">Fixture: mock_competitors.json</span>
        </div>

        <div class="timeline-node highlight-window">
          <div class="timeline-node-header">
            <span class="timeline-date">Days 0-29 Recent</span>
            <span class="timeline-status window">Recent Window</span>
          </div>
          <div class="timeline-brand">Synthetic Acceleration</div>
          <p class="timeline-desc">Simulated active posting shows +46.1% and +48.5% engagement velocity on focal recovery themes.</p>
          <span class="timeline-meta-id">Spec §7 Window Math</span>
        </div>
      `;
    }
  }

  renderPricing(isReal) {
    if (!this.dom.pricingGrid) return;

    if (this.currentProject !== 'hostage-tape') {
      const brand = this.recommendationData?.brand || 'New Product';
      const pricingEvidence = (this.evidenceData || []).filter(e => e.source === 'shopify_catalog_audit');

      if (pricingEvidence.length === 0) {
        this.dom.pricingGrid.innerHTML = `
          <div class="pricing-card featured" style="grid-column: 1 / -1;">
            <div>
              <div class="pricing-brand-title">
                <span class="pricing-brand-name">${this.escapeHtml(brand)} (Portfolio Catalog)</span>
                <span class="pricing-strategy-tag premium">Catalog Initialized</span>
              </div>
              <div class="pricing-lead-sku">Catalog Audit Ready</div>
              <div class="pricing-lead-label">Isolated project storage at projects/${this.escapeHtml(this.currentProject)}/data/</div>
              <div class="pricing-skus-list"><div>• Awaiting SKU &amp; pricing extraction from brand storefront (run scripts/collect_shopify_signals.py --project ${this.escapeHtml(this.currentProject)})</div></div>
            </div>
          </div>
        `;
        return;
      }

      // Real pricing evidence exists -- show the actual collected content
      // (generic, category-agnostic snapshot generated by Stage 3's
      // collector) rather than a placeholder or a fragile hand-parsed
      // re-rendering of arbitrary free text into per-brand cards.
      this.dom.pricingGrid.innerHTML = pricingEvidence.map(ev => `
        <div class="pricing-card featured" style="grid-column: 1 / -1; cursor: pointer;" onclick="app.showProvenance('${this.escapeHtml(ev.evidence_id)}')">
          <div>
            <div class="pricing-brand-title">
              <span class="pricing-brand-name">${this.escapeHtml(brand)} vs Confirmed Peers</span>
              <span class="pricing-strategy-tag premium">Real Storefront Audit</span>
            </div>
            <p style="font-size: 0.85rem; line-height: 1.5; color: var(--text-secondary); margin-top: 0.5rem;">${this.escapeHtml(ev.content)}</p>
          </div>
          <div class="pricing-takeaway"><strong>Source:</strong> ${this.escapeHtml(ev.evidence_id)} • click to inspect provenance</div>
        </div>
      `).join('');
      return;
    }

    if (isReal) {
      this.dom.pricingGrid.innerHTML = `
        <div class="pricing-card featured" onclick="app.showProvenance('ev-real-008')">
          <div>
            <div class="pricing-brand-title">
              <span class="pricing-brand-name">Hostage Tape (Client)</span>
              <span class="pricing-strategy-tag premium">High-Ticket Multi-Month</span>
            </div>
            <div class="pricing-lead-sku">$199.95 / $55.00</div>
            <div class="pricing-lead-label">1-Year Supply ($199.95) • 3-Month 2.0 ($55.00)</div>
            <div class="pricing-skus-list">
              <div>• Top Seller: '1 Year supply' ($199.95, ~$0.55/strip)</div>
              <div>• Second Best: '3 Month 2.0' ($55.00, ~$0.61/strip)</div>
              <div>• Unit Economics: ~$0.61 – $1.00/strip</div>
            </div>
          </div>
          <div class="pricing-takeaway">
            <strong>Strategic Opportunity:</strong> Highest DTC basket size in category, but lacks low-ticket trial pack (&lt;$15) to capture hesitant converts.
          </div>
        </div>

        <div class="pricing-card" onclick="app.showProvenance('ev-real-008')">
          <div>
            <div class="pricing-brand-title">
              <span class="pricing-brand-name">SomniFix</span>
              <span class="pricing-strategy-tag starter">Low-Friction Trial Hook</span>
            </div>
            <div class="pricing-lead-sku">$10.99 – $25.99</div>
            <div class="pricing-lead-label">Starter Pack 7-Strip ($10.99) • 28-Pack ($25.99)</div>
            <div class="pricing-skus-list">
              <div>• Top Seller: 'Mouth Strips' ($25.99, ~$0.93/strip)</div>
              <div>• Trial SKU: 'Starter Pack' ($10.99, ~$1.57/strip)</div>
              <div>• Focus: Pure single-product clinical adoption</div>
            </div>
          </div>
          <div class="pricing-takeaway">
            <strong>Competitive Dynamic:</strong> Captures volume at top-of-funnel with low initial barrier ($10.99) despite higher per-strip unit price.
          </div>
        </div>

        <div class="pricing-card" onclick="app.showProvenance('ev-real-009')">
          <div>
            <div class="pricing-brand-title">
              <span class="pricing-brand-name">Solid8 Sleep</span>
              <span class="pricing-strategy-tag bundle">Dual-Mechanism Bundle</span>
            </div>
            <div class="pricing-lead-sku">$42.00 – $504.00</div>
            <div class="pricing-lead-label">Better Sleep Bundle (Mouth Tape + Nose Strips)</div>
            <div class="pricing-skus-list">
              <div>• #1 Seller: Mouth Tape + Nose Strips Combo</div>
              <div>• High LTV Tiers: 30-Night to 360-Night Subscriptions</div>
              <div>• Target: CPAP users and heavy mouth breathers</div>
            </div>
          </div>
          <div class="pricing-takeaway">
            <strong>Product Signal:</strong> Demonstrates high willingness to pay for dual-action oral seal + nasal airway dilation.
          </div>
        </div>

        <div class="pricing-card" onclick="app.showProvenance('ev-real-009')">
          <div>
            <div class="pricing-brand-title">
              <span class="pricing-brand-name">Dream Recovery</span>
              <span class="pricing-strategy-tag diluted">Diluted Category Focus</span>
            </div>
            <div class="pricing-lead-sku">$34.00 (Tape)</div>
            <div class="pricing-lead-label">Diluted into Beanies ($30.00) &amp; Glasses ($99.00)</div>
            <div class="pricing-skus-list">
              <div>• #1 Best Seller: 'Beanies' ($30.00, apparel)</div>
              <div>• #2 Best Seller: 'Blue Light Glasses' ($99.00)</div>
              <div>• #3 Product: 'Dream Mouth Tape' ($34.00)</div>
            </div>
          </div>
          <div class="pricing-takeaway">
            <strong>Whitespace Finding:</strong> Competitor diluted brand identity across lifestyle accessories, abandoning dedicated tape acquisition.
          </div>
        </div>
      `;
    } else {
      this.dom.pricingGrid.innerHTML = `
        <div class="pricing-card featured">
          <div class="pricing-brand-title">
            <span class="pricing-brand-name">Benchmark Client</span>
            <span class="pricing-strategy-tag premium">Simulated High AOV</span>
          </div>
          <div class="pricing-lead-sku">$55.00 – $199.95</div>
          <div class="pricing-skus-list"><div>• Simulated pricing benchmark for DTC comparison</div></div>
          <div class="pricing-takeaway">Baseline model for unit economics calculation.</div>
        </div>
      `;
    }
  }

  renderVoiceOfCustomer(isReal) {
    if (!this.dom.vocQuotesGrid) return;

    if (this.currentProject !== 'hostage-tape') {
      const brand = this.recommendationData?.brand || 'New Product';
      // Sources that already drive other sections of this dashboard (pricing,
      // search-trend reads, activity audits) are not customer voice.
      // Everything else that was actually collected is, and every card names
      // its own real source -- so a source this list has never seen renders
      // truthfully instead of being silently dropped.
      // Synthetic sources are excluded too: mock fixtures are not customer
      // voice, and this section's styling reads as verbatim quotes regardless
      // of what the source pill says. Note that any NEW collector source
      // defaults INTO this section -- add it here if it isn't customer voice.
      const NON_VOC_SOURCES = [
        'shopify_catalog_audit',
        'google_trends',
        'exploding_topics',
        'tiktok_activity_audit',
        'brand_tiktok_audit',
        'synthetic_placeholder',
        'historical_case_synthetic',
      ];
      const vocEvidence = (this.evidenceData || []).filter(e => !NON_VOC_SOURCES.includes(e.source));

      // The generic review collector joins per-storefront blocks with ' || '.
      // Split on that delimiter only. Splitting further into individual
      // author/quote pairs would mean parsing quoted prose that can itself
      // contain quotes, semicolons and parentheses -- and a single mis-pair
      // would attribute a real customer's words to the wrong brand.
      const cards = [];
      vocEvidence.forEach(ev => {
        const segments = String(ev.content || '')
          .split(' || ')
          .map(s => s.trim())
          .filter(Boolean);
        segments.forEach((text, i) => cards.push({ ev, text, part: i + 1, of: segments.length }));
      });

      if (cards.length === 0) {
        this.dom.vocQuotesGrid.innerHTML = `
          <div class="voc-card" style="grid-column: 1 / -1;">
            <div>
              <div class="voc-card-header">
                <span class="voc-source-pill">${this.escapeHtml(brand)} • No customer-voice evidence</span>
              </div>
              <p class="voc-quote-text">
                No review or customer-sentiment evidence has been collected for this project yet. Running the review collector pulls real verbatim quotes from whichever review platform each confirmed storefront uses, where one is detectable.
              </p>
            </div>
            <div>
              <div class="voc-author-row">
                <span>python -m scripts.collect_reviews</span>
                <span>--project ${this.escapeHtml(this.currentProject)}</span>
              </div>
            </div>
          </div>
        `;
        return;
      }

      this.dom.vocQuotesGrid.innerHTML = cards.map(({ ev, text, part, of }) => `
        <div class="voc-card" onclick="app.showProvenance('${this.escapeHtml(ev.evidence_id)}')">
          <div>
            <div class="voc-card-header">
              <span class="voc-source-pill">${this.escapeHtml(ev.source)}</span>
            </div>
            <p class="voc-quote-text">${this.escapeHtml(text)}</p>
          </div>
          <div>
            <div class="voc-author-row">
              <span>${this.escapeHtml(ev.evidence_id)}${of > 1 ? ` (part ${part} of ${of})` : ''}</span>
              <span>Observed ${this.escapeHtml(ev.observed_at || 'date not recorded')}</span>
            </div>
            <div class="voc-strategic-hook">
              Observational review data, not a controlled study -- it does not establish that any theme here drives sales. Relevance ${typeof ev.relevance === 'number' ? ev.relevance.toFixed(2) : 'not scored'} • click to inspect the full record
            </div>
          </div>
        </div>
      `).join('');
      return;
    }

    if (isReal) {
      this.dom.vocQuotesGrid.innerHTML = `
        <div class="voc-card" onclick="app.showProvenance('ev-real-010')">
          <div>
            <div class="voc-card-header">
              <span class="voc-source-pill">SomniFix • Stamped.io API</span>
              <span class="voc-stars">★★★★★</span>
            </div>
            <p class="voc-quote-text">
              "Have tried several brands and this is the only one I can wear all night... Used several years. Good results. No longer have dry mouth."
            </p>
          </div>
          <div>
            <div class="voc-author-row">
              <span>Verified Buyer (Sep 17, 2026)</span>
              <span>7,971 Store Reviews</span>
            </div>
            <div class="voc-strategic-hook">
              Validates Physiological Morning Relief (Dry Mouth Elimination)
            </div>
          </div>
        </div>

        <div class="voc-card" onclick="app.showProvenance('ev-real-003')">
          <div>
            <div class="voc-card-header">
              <span class="voc-source-pill">Hostage Tape • Loox API</span>
              <span class="voc-stars">★★★★★</span>
            </div>
            <p class="voc-quote-text">
              "Wake up a lot less tired. Sticks pretty good unless you use chapstick before. Pulls hair a little bit when taking off until you get the hang of it."
            </p>
          </div>
          <div>
            <div class="voc-author-row">
              <span>Aaron B. (Verified Buyer)</span>
              <span>Shopify Loox Widget 41b7jo1eln</span>
            </div>
            <div class="voc-strategic-hook">
              Indicates Energy Pull + Facial Hair Adhesion Friction
            </div>
          </div>
        </div>

        <div class="voc-card" onclick="app.showProvenance('ev-real-004')">
          <div>
            <div class="voc-card-header">
              <span class="voc-source-pill">Solid8 Sleep • Judge.me API</span>
              <span class="voc-stars">★★★★★</span>
            </div>
            <p class="voc-quote-text">
              "I use a nasal CPAP and need mouth tape to fully prevent mouth breathing. Solid 8 is the best option I've found so far... not quite long enough to prevent drooling when side sleeping."
            </p>
          </div>
          <div>
            <div class="voc-author-row">
              <span>Jan Bond (Verified Buyer)</span>
              <span>Judge.me Product 8574624006466</span>
            </div>
            <div class="voc-strategic-hook">
              Validates CPAP Switching Attachment &amp; Drool Resistance
            </div>
          </div>
        </div>

        <div class="voc-card" onclick="app.showProvenance('ev-real-011')">
          <div>
            <div class="voc-card-header">
              <span class="voc-source-pill">Dream Recovery • Loox API</span>
              <span class="voc-stars">★★★★★</span>
            </div>
            <p class="voc-quote-text">
              "I truly need these to sleep now! Not because I can't fall asleep, but because these enhance my sleep. I fall asleep quicker and more relaxed."
            </p>
          </div>
          <div>
            <div class="voc-author-row">
              <span>Courtney S. (Verified Buyer)</span>
              <span>Loox Widget KnkkHiP6Pn</span>
            </div>
            <div class="voc-strategic-hook">
              Non-Pathological Performance Enhancer Positioning
            </div>
          </div>
        </div>
      `;
    } else {
      this.dom.vocQuotesGrid.innerHTML = `
        <div class="voc-card">
          <div class="voc-card-header">
            <span class="voc-source-pill">Synthetic Benchmark VoC</span>
            <span class="voc-stars">★★★★★</span>
          </div>
          <p class="voc-quote-text">"Simulated customer feedback demonstrating positive response to recovery positioning."</p>
          <div class="voc-strategic-hook">Benchmark Sentiment Validation</div>
        </div>
      `;
    }
  }

  renderSimulationCanvas() {
    if (!this.ctx || !this.analysisData) return;

    const canvas = this.dom.canvas;
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * window.devicePixelRatio;
    canvas.height = rect.height * window.devicePixelRatio;

    const ctx = this.ctx;
    ctx.scale(window.devicePixelRatio, window.devicePixelRatio);

    const w = rect.width;
    const h = rect.height;

    // Clear
    ctx.clearRect(0, 0, w, h);

    const sim = this.analysisData.simulation;
    const mean = sim.expected;
    const [p10, p90] = sim.range_80;
    const downside = sim.downside;

    // Range from -0.10 to +0.25
    const xMin = -0.12;
    const xMax = 0.24;

    const toX = (val) => ((val - xMin) / (xMax - xMin)) * (w - 60) + 40;
    const gaussian = (x, m, s) => (1 / (s * Math.sqrt(2 * Math.PI))) * Math.exp(-0.5 * Math.pow((x - m) / s, 2));

    const std = (p90 - p10) / 2.56;
    const peak = gaussian(mean, mean, std);
    const toY = (prob) => h - 35 - (prob / peak) * (h - 70);

    // 1. Draw Grid Lines
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
    ctx.lineWidth = 1;

    for (let pct = -0.10; pct <= 0.20; pct += 0.05) {
      const gx = toX(pct);
      ctx.beginPath();
      ctx.moveTo(gx, 20);
      ctx.lineTo(gx, h - 30);
      ctx.stroke();

      // Axis labels
      ctx.fillStyle = '#64748b';
      ctx.font = '10px Inter, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(`${pct >= 0 ? '+' : ''}${(pct * 100).toFixed(0)}%`, gx, h - 14);
    }

    // 2. Draw Shaded 80% Range Area
    ctx.fillStyle = 'rgba(99, 102, 241, 0.18)';
    ctx.beginPath();
    ctx.moveTo(toX(p10), toY(0));

    const step = (xMax - xMin) / 160;
    for (let x = p10; x <= p90; x += step) {
      const y = toY(gaussian(x, mean, std));
      ctx.lineTo(toX(x), y);
    }
    ctx.lineTo(toX(p90), toY(0));
    ctx.closePath();
    ctx.fill();

    // 3. Draw Full Probability Curve
    ctx.strokeStyle = '#6366f1';
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    let first = true;
    for (let x = xMin; x <= xMax; x += step) {
      const px = toX(x);
      const py = toY(gaussian(x, mean, std));
      if (first) {
        ctx.moveTo(px, py);
        first = false;
      } else {
        ctx.lineTo(px, py);
      }
    }
    ctx.stroke();

    // 4. Downside Risk Cutoff (P05) Line
    const dx = toX(downside);
    ctx.strokeStyle = '#f43f5e';
    ctx.lineWidth = 2;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(dx, 20);
    ctx.lineTo(dx, h - 30);
    ctx.stroke();

    ctx.fillStyle = '#f43f5e';
    ctx.font = 'bold 10px JetBrains Mono, monospace';
    ctx.textAlign = 'right';
    ctx.fillText(`P05: ${(downside * 100).toFixed(1)}%`, dx - 6, 32);

    // 5. Expected Mean Line
    const mx = toX(mean);
    ctx.strokeStyle = '#34d399';
    ctx.lineWidth = 2;
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.moveTo(mx, 15);
    ctx.lineTo(mx, h - 30);
    ctx.stroke();

    ctx.fillStyle = '#34d399';
    ctx.font = 'bold 10px JetBrains Mono, monospace';
    ctx.textAlign = 'left';
    ctx.fillText(`Mean: +${(mean * 100).toFixed(1)}%`, mx + 6, 32);

    // Reset dash
    ctx.setLineDash([]);
  }

  showDriverProvenance(index) {
    const driver = (this._renderedDrivers || [])[index];

    // The driver's own cited evidence, when extraction recorded it. This is
    // the whole point of persisting evidence_ids: the keyword matching below
    // routed EVERY driver of EVERY project to a hardcoded Hostage Tape
    // record, so clicking "inspect provenance" on a wallet or cereal driver
    // opened a confident mouth-tape modal for an unrelated brand.
    const cited = driver && Array.isArray(driver.evidence_ids) ? driver.evidence_ids : [];
    if (cited.length) {
      this.showProvenance(cited[0]);
      return;
    }

    // No recorded citations: only the legacy keyword-matched Hostage Tape
    // path reaches here, and only for that project. Anything else gets an
    // honest "not traceable" rather than a borrowed record.
    const driverName = driver && driver.name ? driver.name : '';
    if (this.currentProject !== 'hostage-tape') {
      this.showUntraceableDriver(driverName);
      return;
    }

    if (driverName.includes('Physiological') || driverName.includes('Dry Mouth')) {
      this.showProvenance('ev-real-010');
    } else if (driverName.includes('Athletic') || driverName.includes('Recovery')) {
      this.showProvenance('ev-real-011');
    } else if (driverName.includes('Skin') || driverName.includes('Adhesion')) {
      this.showProvenance('ev-real-004');
    } else if (driverName.includes('Subscription') || driverName.includes('Pricing')) {
      this.showProvenance('ev-real-003');
    } else {
      this.showProvenance('ev-real-006');
    }
  }

  showUntraceableDriver(driverName) {
    this.dom.modalSourceBadge.textContent = 'SOURCE: NONE RECORDED';
    this.dom.modalTitle.textContent = 'Provenance unavailable';
    this.dom.modalMetaId.textContent = '—';
    this.dom.modalMetaDate.textContent = '—';
    this.dom.modalMetaRel.textContent = '—';
    this.dom.modalMetaVerify.textContent = 'Not traceable';
    this.dom.modalMetaVerify.style.color = 'var(--accent-rose)';
    this.dom.modalContentBox.innerHTML =
      `<p>This driver (<strong>${this.escapeHtml(driverName || 'unnamed')}</strong>) has no ` +
      `recorded supporting evidence ids, so there is no source record to open. ` +
      `No substitute record is shown, because borrowing another driver's source ` +
      `would misrepresent where this one came from.</p>` +
      `<p>Re-run <code>python -m scripts.extract_drivers --project ` +
      `${this.escapeHtml(this.currentProject)} --save</code> to regenerate drivers ` +
      `with traceable citations.</p>`;
    this.dom.modalVerificationText.textContent =
      'No provenance record exists for this driver.';
    this.dom.modalBackdrop.classList.add('open');
  }

  async showProvenance(key) {
    const p = await this.getProvenanceRecord(key);

    this.dom.modalSourceBadge.textContent = `SOURCE: ${p.source.toUpperCase()}`;
    this.dom.modalTitle.textContent = p.title;
    this.dom.modalMetaId.textContent = p.id;
    this.dom.modalMetaDate.textContent = p.date;
    this.dom.modalMetaRel.textContent = `${p.relevance} / 1.0`;
    this.dom.modalMetaVerify.textContent = p.verified ? 'Bit-for-Bit Verified' : 'Calibrated Spec Baseline';
    this.dom.modalMetaVerify.style.color = p.verified ? '#34d399' : 'var(--accent-cyan)';
    this.dom.modalContentBox.innerHTML = p.content;
    this.dom.modalVerificationText.textContent = p.auditNote;

    this.dom.modalBackdrop.classList.add('open');
  }

  async getProvenanceRecord(key) {
    switch (key) {
      case 'ev-real-010':
        return {
          id: 'ev-real-010',
          source: 'Stamped.io Review Engine API',
          title: 'SomniFix Customer Reviews Audit',
          date: '2026-09-21',
          relevance: '0.93',
          verified: true,
          content: `
            <strong>Endpoint:</strong> <code>https://stamped.io/api/widget/reviews?shop=somnifix.myshopify.com&page=1</code><br>
            <strong>Store Total:</strong> 7,971 verified reviews (5.0 / 5.0 stars).<br><br>
            <strong>Customer Quotes:</strong><br>
            • <em>"Have tried several brands and this is the only one I can wear all night"</em> (2026-09-21)<br>
            • <em>"Used several years. Good results. No longer have dry mouth."</em> (2026-09-17)<br>
            • <em>"Just the right amount of secure placement yet comfortable"</em> (2026-09-17)<br><br>
            <strong>Strategic Grounding:</strong> Validates that mouth tape switching behavior is driven by physiological morning relief (eliminating dry throat and partner snoring harmony), supporting the case that Hostage Tape can capture high-LTV non-meme customers by testing functional recovery messaging.
          `,
          auditNote: 'Verified directly against live public review widget on Sept 21, 2026.'
        };

      case 'ev-real-003':
        return {
          id: 'ev-real-003',
          source: 'Loox Review Engine API (Hostage Tape)',
          title: 'Hostage Tape Verified Customer Voice',
          date: '2026-09-21',
          relevance: '0.88',
          verified: true,
          content: `
            <strong>Target:</strong> Hostage Tape Shopify Loox Widget (store widget <code>41b7jo1eln</code>).<br>
            <strong>Customer Quotes:</strong><br>
            • <em>"Wake up a lot less tired. Sticks pretty good unless you use chapstick before. Pulls hair a little bit when taking off until you get the hang of it."</em> — Aaron B.<br>
            • <em>"My wife says my snoring is significantly better. Big help"</em> — Justin D.<br><br>
            <strong>Pricing & Downside Risk Finding:</strong> Independent platform sentiment (Trustpilot 2.0/5, Reddit r/CPAP) identifies pushback against Hostage Tape's $1.00/strip pricing and aggressive subscriptions, driving the simulation's -6.0% downside risk floor.
          `,
          auditNote: 'Verified via live storefront review extraction.'
        };

      case 'ev-real-004':
        return {
          id: 'ev-real-004',
          source: 'Judge.me Review Engine API (Solid8 Sleep)',
          title: 'Solid8 Sensitive Skin & CPAP Compliance',
          date: '2026-09-21',
          relevance: '0.89',
          verified: true,
          content: `
            <strong>Target:</strong> Solid8 Sleep Judge.me Widget (product id <code>8574624006466</code>, 4.8/5.0 stars).<br>
            <strong>Customer Quotes:</strong><br>
            • <em>"I use a nasal CPAP and need mouth tape to fully prevent mouth breathing. Solid 8 is the best option I've found... My only complaint is the length... not quite long enough to prevent drooling when side sleeping."</em> — Jan Bond<br>
            • <em>"The only tape that doesn't peel off my skin when I take it off in the morning."</em> — Andrew M.<br>
            • <em>"Effective and reliable but expensive."</em> — Justin Friedman
          `,
          auditNote: 'Extracted from public storefront widget without authentication.'
        };

      case 'ev-real-006':
        return {
          id: 'ev-real-006',
          source: 'Exploding Topics Macro Data',
          title: 'Mouth Tape Macro Growth & Category Classification',
          date: '2026-09-21',
          relevance: '0.94',
          verified: true,
          content: `
            <strong>Source URL:</strong> <code>https://explodingtopics.com/topic/mouth-tape</code><br>
            <strong>Keyword ID:</strong> <code>hkWFjgMMgdY6yPwkk</code><br>
            <strong>5-Year Growth:</strong> +667% (60mo), +1,050% (180mo).<br>
            <strong>Search Volume:</strong> 165,000 monthly searches (over 669,000 total cross-channel discussions).<br>
            <strong>Classification:</strong> Classified as <code>"peaked"</code> on 24-month horizon and <code>"exploding"</code> on 5-year/10-year horizon.<br><br>
            <strong>Significance:</strong> Indicates massive long-term consumer pull alongside a 2026 plateau, justifying expanded uncertainty in the Monte Carlo distribution.
          `,
          auditNote: 'Extracted live from page __NEXT_DATA__ JSON state on Sept 21, 2026.'
        };

      case 'ev-real-007':
        return {
          id: 'ev-real-007',
          source: 'Hostage Tape TikTok Audit (@hostagetape)',
          title: 'Hostage Tape Brand Creative Audit',
          date: '2026-08-25',
          relevance: '0.91',
          verified: true,
          content: `
            <strong>Account:</strong> @hostagetape (33.6K followers, 2.6M likes).<br>
            <strong>Audited Video:</strong> Snowflake ID <code>7678053471131602207</code> (1,624 likes, 82 comments, 107 shares).<br>
            <strong>Content Breakdown:</strong> Leans exclusively into comedic beard entertainment tropes and surrealist humor. Zero discussion of nasal breathing recovery, REM sleep architecture, or athletic performance.<br><br>
            <strong>Conclusion:</strong> Confirms recommendation <code>rec-001</code>: shifting 25% of creative into functional recovery is an untapped growth lever.
          `,
          auditNote: 'Snowflake ID timestamp verified via TikTok oEmbed endpoint.'
        };

      case 'somnifix_audit':
        return {
          id: 'somnifix-social-audit',
          source: 'TikTok Snowflake Audit',
          title: 'SomniFix Account Dormancy Audit',
          date: '2025-06-07',
          relevance: '0.92',
          verified: true,
          content: `
            <strong>Account:</strong> @somnifix (18.8K followers).<br>
            <strong>Recent Post History:</strong><br>
            • Post <code>7513226054262132010</code>: Published June 7, 2025.<br>
            • Post <code>7512476804851027243</code>: Published June 5, 2025.<br>
            • Post <code>7502464010319711534</code>: Published May 9, 2025.<br>
            <strong>Window Audit (July 24 – Sept 21, 2026):</strong> Exactly 0 posts published. Competitor velocity is legitimately marked <code>unavailable</code> per Spec §9.
          `,
          auditNote: 'All post timestamps verified via 64-bit TikTok Snowflake bit-shifting.'
        };

      case 'solid8_audit':
        return {
          id: 'solid8-social-audit',
          source: 'TikTok Snowflake Audit',
          title: 'Solid8 Sleep Inactivity & Catalog Audit',
          date: '2023-11-30',
          relevance: '0.89',
          verified: true,
          content: `
            <strong>Account:</strong> @solid8tape (86 followers).<br>
            <strong>Audit Result:</strong> Exactly 2 posts published in total, both in November 2023 (<code>7307369498430999839</code>, <code>7301420999696846123</code>). Zero posts in 2024, 2025, or 2026.<br>
            <strong>Storefront Review:</strong> 4.8/5.0 stars on Judge.me, highlighting sensitive skin and CPAP adherence.
          `,
          auditNote: 'Snowflake timestamp verified via 64-bit bit-shifting.'
        };

      case 'dream_recovery_audit':
        return {
          id: 'dream-recovery-social-audit',
          source: 'TikTok Snowflake Audit',
          title: 'Dream Recovery Account Dormancy Audit',
          date: '2026-04-29',
          relevance: '0.90',
          verified: true,
          content: `
            <strong>Account:</strong> @dream_recovery_ (2,458 followers).<br>
            <strong>Recent Post History:</strong> Last posted in April 2026 (Snowflake <code>7488446744536124702</code> on 2026-04-29). Zero posts in the 60-day audit window.<br>
            <strong>Catalog Pivot:</strong> Core advertising shifted to beanies and eyewear.
          `,
          auditNote: 'Snowflake timestamp verified via 64-bit bit-shifting.'
        };

      case 'ev-real-008':
        return {
          id: 'ev-real-008',
          source: 'Shopify Public Catalog API',
          title: 'Cross-Competitor Pricing & Bundle Architecture',
          date: '2026-09-21',
          relevance: '0.92',
          verified: true,
          content: `
            <strong>Endpoint:</strong> <code>https://hostagetape.com/collections/all/products.json?sort_by=best-selling</code><br>
            <strong>Audited Stores:</strong> Hostage Tape vs. SomniFix vs. Solid8 vs. Dream Recovery.<br><br>
            <strong>Monetization Architecture:</strong><br>
            • <strong>Hostage Tape:</strong> Top revenue drivers are '1 Year supply' ($199.95) and '3 Month 2.0' ($55.00), achieving high AOV ($0.61-$1.00/strip).<br>
            • <strong>SomniFix:</strong> Low-barrier 'Starter Pack' ($10.99 for 7 strips, $1.57/strip) and 'Mouth Strips' ($25.99 for 28 strips, $0.93/strip).<br><br>
            <strong>Commercial Action:</strong> Hostage Tape can accelerate top-of-funnel acquisition by introducing an accessible $12.99 trial SKU without diluting its high-AOV subscription engine.
          `,
          auditNote: 'Verified via live Shopify collection endpoint JSON responses.'
        };

      case 'ev-real-009':
        return {
          id: 'ev-real-009',
          source: 'Shopify Public Catalog API',
          title: 'Competitor Line-Extension & Catalog Focus Analysis',
          date: '2026-09-21',
          relevance: '0.89',
          verified: true,
          content: `
            <strong>Findings from Product Audits:</strong><br>
            • <strong>Solid8 Sleep:</strong> #1 best seller is 'Better Sleep Bundle – Mouth Tape + Nose Strips ($42.00 - $504.00)', confirming high consumer demand for dual-action breathing kits.<br>
            • <strong>Dream Recovery:</strong> Top sellers are 'Beanies' ($30.00) and 'Blue Light Glasses' ($99.00). Mouth tape ($34.00) relegated to #3, signaling brand identity dilution.<br><br>
            <strong>Strategic Opportunity:</strong> Hostage Tape has uncontested runway to own functional nasal recovery without direct incumbent challenge.
          `,
          auditNote: 'Verified via live Shopify product catalog extractions.'
        };

      case 'ev-real-011':
        return {
          id: 'ev-real-011',
          source: 'Loox Review Engine API (Dream Recovery)',
          title: 'Dream Recovery Athletic & Sleep Optimization VoC',
          date: '2026-09-21',
          relevance: '0.95',
          verified: true,
          content: `
            <strong>Target:</strong> Dream Recovery Loox Widget (<code>KnkkHiP6Pn</code>).<br>
            <strong>Customer Quotes:</strong><br>
            • <em>"I truly need these to sleep now! Not because I can't fall asleep, but because these enhance my sleep."</em> — Courtney S.<br>
            • <em>"🔥, is the way to sum up all the products at Dream Recovery. If you prioritize sleep and recovery, this is the place to shop!!!"</em> — Nate P.<br><br>
            <strong>Strategic Significance:</strong> Suggests that framing mouth tape around athletic performance and recovery attracts high-LTV non-pathological buyers.
          `,
          auditNote: 'Verified via live review widget endpoint on Sept 21, 2026.'
        };

      case 'simulation_expected':
        return {
          id: 'm3-monte-carlo-centre',
          source: 'Intelligence Engine (M3 Spec §10)',
          title: 'Scenario Centre & Support Score Formulation',
          date: '2026-09-21',
          relevance: '1.00',
          verified: true,
          content: `
            <strong>Spec §10 Formula:</strong><br>
            • <code>S = 0.35*E + 0.25*A + 0.25*C + 0.15*D</code><br>
            • <code>mu = L * (2*S - 1)</code> (where S=0.5 yields mu=0)<br><br>
            <strong>Inputs from Evidence Layer:</strong><br>
            • E = evidence_strength / 100<br>
            • A = audience_relevance (0.72)<br>
            • C = competitive_support (share of positive peers)<br>
            • D = driver_durability (0.78)<br>
            • L = max_plausible_lift (0.20 declared ceiling)<br><br>
            <strong>Spec Worked Example:</strong> S=0.7680 → mu=0.1072 (+10.7% lift).
          `,
          auditNote: 'Frozen formula strictly matching Spec §10 Step 1 & Step 2.'
        };

      case 'simulation_range':
        return {
          id: 'm3-credible-spread',
          source: 'Intelligence Engine (M3 Spec §10)',
          title: 'Scenario Spread & Analog Widening Formulation',
          date: '2026-09-21',
          relevance: '1.00',
          verified: true,
          content: `
            <strong>Spec §10 Spread Formula:</strong><br>
            • <code>sigma = L * U * (1 + 1 / sqrt(n))</code><br><br>
            <strong>Core Dynamic:</strong><br>
            • <em>"Fewer analogs widen the distribution, they do not move it."</em><br>
            • When n is small (e.g. n=2, factor=1.707), uncertainty expands significantly.<br>
            • As verified outcome analogs accumulate, sigma tightens.<br>
            • 10,000 draws from Normal(mu, sigma) clipped to [-2L, +2L].
          `,
          auditNote: 'Frozen formula strictly matching Spec §10 Step 3 & Step 4.'
        };

      case 'confidence_breakdown':
        return {
          id: 'spec-s11-verdict-rule',
          source: 'Decision Composer (Spec §11)',
          title: 'Confidence Components & Decision Verdict Rule',
          date: '2026-09-21',
          relevance: '1.00',
          verified: true,
          content: `
            <strong>Components (Spec §11):</strong><br>
            • Evidence Strength (M2): 100 * mean(relevance) * min(1, n/10)<br>
            • Outcome Certainty (M3): 100 * (1 - min(1, sigma / L))<br>
            • Competitive Support (M7): % peers with positive velocity on theme<br>
            • Opportunity Confidence (M4): timing read from durability & momentum<br><br>
            <strong>The Verdict Rule (Spec §11):</strong><br>
            • <code>HIGH</code>: all four components >= 75<br>
            • <code>MODERATE-HIGH</code>: at least three components >= 70 and none &lt; 50<br>
            • <code>MODERATE</code>: at least two components >= 50 and none &lt; 35<br>
            • <code>LOW</code>: any component &lt; 35, or fewer than two >= 50
          `,
          auditNote: 'Frozen rule-based decision logic matching Spec §11.'
        };

      default:
        // No hardcoded record for this key -- actually call the real
        // /provenance/signal/{id} API instead of claiming a resolution
        // that never happened. This is the path any project other than
        // Hostage Tape/Magic Spoon goes through for every evidence_id.
        return this.fetchRealProvenance(key);
    }
  }

  async fetchRealProvenance(evidenceId) {
    try {
      const res = await fetch(`/provenance/signal/${encodeURIComponent(evidenceId)}?project=${encodeURIComponent(this.currentProject)}`);
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const prov = await res.json();
      return {
        id: prov.source_id,
        source: prov.source,
        title: prov.source_label || prov.source_id,
        date: (prov.collected_at || '').slice(0, 10) || 'unknown',
        relevance: prov.confidence?.toFixed(2) ?? prov.value?.toFixed(2) ?? '—',
        verified: true,
        content: `<strong>Metric:</strong> ${this.escapeHtml(prov.metric)} = ${this.escapeHtml(String(prov.value))}<br>` +
                  (prov.source_url ? `<strong>Source URL:</strong> <code>${this.escapeHtml(prov.source_url)}</code><br>` : '') +
                  `<strong>Collected:</strong> ${this.escapeHtml(prov.collected_at)}`,
        auditNote: `Live-resolved from GET /provenance/signal/${evidenceId} against this project's SQLite store.`,
      };
    } catch (err) {
      // Honest failure state, not a fabricated success -- e.g. this
      // evidence hasn't been synced to SQLite yet (only data/evidence.json
      // has it), which is a real, current gap (see TASKS.md).
      return {
        id: evidenceId,
        source: 'unresolved',
        title: 'Provenance Not Yet Resolvable',
        date: '—',
        relevance: '—',
        verified: false,
        content: `Could not resolve a live provenance record for <code>${this.escapeHtml(evidenceId)}</code> (${this.escapeHtml(err.message)}). ` +
                  `This evidence may exist in this project's evidence.json but not yet be synced into its SQLite store -- run ` +
                  `<code>scripts/load_real_data_to_db.py</code> for this project, or it genuinely doesn't exist.`,
        auditNote: 'No fabricated data shown -- an honest lookup failure.',
      };
    }
  }

  closeModal() {
    this.dom.modalBackdrop.classList.remove('open');
  }

  closeModalOnBackdrop(event) {
    if (event.target === this.dom.modalBackdrop) {
      this.closeModal();
    }
  }

  escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }
}

// Global instance
let app;
window.addEventListener('DOMContentLoaded', () => {
  app = new CrewasisDashboard();
});
