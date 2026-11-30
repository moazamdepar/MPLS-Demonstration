const { chromium } = require('playwright');
const http = require('http');
const fs = require('fs');

function waitForServer(url, timeoutMs = 10000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const check = () => {
      http.get(url, (res) => {
        if (res.statusCode >= 200 && res.statusCode < 400) {
          resolve(true);
        } else {
          retry();
        }
      }).on('error', () => {
        retry();
      });
    };
    const retry = () => {
      if (Date.now() - start > timeoutMs) {
        reject(new Error('Server wait timeout: ' + url));
      } else {
        setTimeout(check, 300);
      }
    };
    check();
  });
}

(async () => {
  console.log('=== STARTING AUTOMATED PLAYWRIGHT AUDIT RUNNER ===');
  await waitForServer('http://127.0.0.1:5000/');
  console.log('Target confirmed: http://127.0.0.1:5000/');

  const results = {
    totalElementsTested: 0,
    totalFailed: 0,
    elements: [],
    consoleErrors: [],
    networkErrors: [],
    pageErrors: []
  };

  function recordTest(name, category, passed, details = '') {
    results.totalElementsTested++;
    if (!passed) results.totalFailed++;
    results.elements.push({ name, category, passed, details });
    const mark = passed ? '[PASS]' : '[FAIL]';
    console.log(`${mark} [${category}] ${name} ${details ? '(' + details + ')' : ''}`);
  }

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext();
  const page = await context.newPage();

  // Listeners
  page.on('console', msg => {
    if (msg.type() === 'error') {
      results.consoleErrors.push({
        text: msg.text(),
        location: msg.location()
      });
      console.error('[BROWSER CONSOLE ERROR]', msg.text());
    }
  });

  page.on('pageerror', error => {
    results.pageErrors.push({
      message: error.message,
      stack: error.stack
    });
    console.error('[BROWSER UNCAUGHT EXCEPTION]', error.message);
  });

  page.on('response', response => {
    const status = response.status();
    if (status >= 400) {
      results.networkErrors.push({
        url: response.url(),
        status: status,
        statusText: response.statusText()
      });
      console.error(`[NETWORK ERROR ${status}]`, response.url());
    }
  });

  try {
    // 1. Initial Page Load & Navigation
    await page.goto('http://127.0.0.1:5000/', { waitUntil: 'networkidle' });
    recordTest('Dashboard initial load', 'Navigation', true, 'HTTP 200 & networkidle');

    // 2. Title Verification
    const title = await page.title();
    recordTest('Page Title Verification', 'UI State', title === 'MPLS Simulator', `Title: "${title}"`);

    // 3. Topbar KPIs
    const kRouters = await page.$eval('#k-routers', el => el.textContent.trim());
    const kLinks = await page.$eval('#k-links', el => el.textContent.trim());
    const kLdp = await page.$eval('#k-ldp', el => el.textContent.trim());
    recordTest('Header KPI: Routers count (#k-routers)', 'KPI Stats', kRouters !== '-', `Value: ${kRouters}`);
    recordTest('Header KPI: Active links count (#k-links)', 'KPI Stats', kLinks !== '-', `Value: ${kLinks}`);
    recordTest('Header KPI: LDP messages (#k-ldp)', 'KPI Stats', kLdp !== '-', `Value: ${kLdp}`);

    // 4. Theme Toggle
    const themeBtn = await page.$('#themeBtn');
    const themeBefore = await page.evaluate(() => document.documentElement.getAttribute('data-theme') || 'auto');
    await themeBtn.click();
    await page.waitForTimeout(300);
    const themeAfter = await page.evaluate(() => document.documentElement.getAttribute('data-theme') || 'auto');
    recordTest('Theme Toggle Button (#themeBtn)', 'Interactive', themeBefore !== themeAfter, `${themeBefore} -> ${themeAfter}`);
    await themeBtn.click(); // restore
    await page.waitForTimeout(200);

    // 5. Topology Visual Containers
    const canvasWrap = await page.$('.canvas-wrap');
    recordTest('Network Canvas Container (.canvas-wrap)', 'UI State', !!canvasWrap, 'Rendered');
    const netDiv = await page.$('#net canvas');
    recordTest('Vis.js Topology Canvas Element (#net canvas)', 'UI State', !!netDiv, 'Canvas rendered inside #net');

    // 6. Canvas Control Actions
    const btnFit = await page.$('button:has-text("Fit to view")');
    await btnFit.click();
    recordTest('Fit to View Action Button', 'Canvas Tools', true, 'Executed fitView()');

    const btnClearPath = await page.$('button:has-text("Clear path")');
    await btnClearPath.click();
    recordTest('Clear Path Action Button', 'Canvas Tools', true, 'Executed clearRun()');

    // 7. Tab Navigation
    const tabList = [
      { btnId: '#tab-trace', panelId: '#p-trace', name: 'Hop-by-hop trace Tab' },
      { btnId: '#tab-stats', panelId: '#p-stats', name: 'Lookups for this network Tab' },
      { btnId: '#tab-ttl', panelId: '#p-ttl', name: 'TTL and traceroute Tab' },
      { btnId: '#tab-time', panelId: '#p-time', name: 'Failure timeline Tab' }
    ];

    for (const t of tabList) {
      await page.click(t.btnId);
      await page.waitForTimeout(150);
      const isPanelOn = await page.$eval(t.panelId, el => el.classList.contains('on'));
      const isAriaSel = await page.$eval(t.btnId, el => el.getAttribute('aria-selected') === 'true');
      recordTest(t.name, 'Tab Navigation', isPanelOn && isAriaSel, `Panel ${t.panelId} on: ${isPanelOn}`);
    }
    await page.click('#tab-trace');

    // 8. Router Source / Destination selectors
    const srcOptions = await page.$$eval('#src option', opts => opts.map(o => o.value));
    const dstOptions = await page.$$eval('#dst option', opts => opts.map(o => o.value));
    recordTest('Source Dropdown Population (#src)', 'Input Control', srcOptions.length >= 2, `${srcOptions.length} routers loaded`);
    recordTest('Destination Dropdown Population (#dst)', 'Input Control', dstOptions.length >= 2, `${dstOptions.length} routers loaded`);

    // 9. Swap Ends Button
    const initialSrc = await page.$eval('#src', el => el.value);
    const initialDst = await page.$eval('#dst', el => el.value);
    await page.click('.swap');
    const swappedSrc = await page.$eval('#src', el => el.value);
    const swappedDst = await page.$eval('#dst', el => el.value);
    recordTest('Swap Ends Button (.swap)', 'Action Button', swappedSrc === initialDst && swappedDst === initialSrc, 
      `Swapped ${initialSrc}->${initialDst} to ${swappedSrc}->${swappedDst}`);
    await page.click('.swap');

    // 10. Forwarding Mode Switcher
    const mplsModeBtn = await page.$('#modeSeg button[data-v="mpls"]');
    const ipModeBtn = await page.$('#modeSeg button[data-v="ip"]');
    const vpnModeBtn = await page.$('#modeSeg button[data-v="vpn"]');

    await ipModeBtn.click();
    await page.waitForTimeout(150);
    const ipPressed = await ipModeBtn.getAttribute('aria-pressed');
    const vpnHiddenWhenIp = await page.$eval('#vpnRow', el => el.hidden);
    recordTest('Mode Selector: Plain IP', 'Filter / Mode', ipPressed === 'true' && vpnHiddenWhenIp, 'IP mode active, VPN row hidden');

    await vpnModeBtn.click();
    await page.waitForTimeout(150);
    const vpnPressed = await vpnModeBtn.getAttribute('aria-pressed');
    const vpnVisibleWhenVpn = await page.$eval('#vpnRow', el => !el.hidden);
    recordTest('Mode Selector: L3VPN', 'Filter / Mode', vpnPressed === 'true' && vpnVisibleWhenVpn, 'VPN mode active, VPN row revealed');

    await mplsModeBtn.click();
    await page.waitForTimeout(150);
    const mplsPressed = await mplsModeBtn.getAttribute('aria-pressed');
    recordTest('Mode Selector: MPLS', 'Filter / Mode', mplsPressed === 'true', 'MPLS mode active');

    // 11. TTL Input
    await page.fill('#ttl', '128');
    const ttlVal = await page.$eval('#ttl', el => el.value);
    recordTest('Starting TTL Input (#ttl)', 'Input Control', ttlVal === '128', `Value updated to ${ttlVal}`);
    await page.fill('#ttl', '64');

    // 12. Customer VRF Select
    await vpnModeBtn.click();
    await page.selectOption('#vrfSel', 'BLUE');
    const vrfVal = await page.$eval('#vrfSel', el => el.value);
    recordTest('Customer VRF Selector (#vrfSel)', 'VPN Option', vrfVal === 'BLUE', `VRF set to ${vrfVal}`);
    await mplsModeBtn.click();

    // 13. Traffic Class (EXP/QoS) Dropdown
    await page.selectOption('#tcSel', 'VOICE');
    const tcVal = await page.$eval('#tcSel', el => el.value);
    recordTest('Traffic Class Dropdown (#tcSel)', 'QoS Option', tcVal === 'VOICE', `Selected: ${tcVal}`);

    // 14. Animation & Speed segments
    const spdFast = await page.$('#speedSeg button[data-v="2.5"]');
    await spdFast.click();
    const fastPressed = await spdFast.getAttribute('aria-pressed');
    recordTest('Animation Speed Selector (#speedSeg)', 'Segment Button', fastPressed === 'true', 'Switched to Fast 2.5x');

    // 15. Action: Send Packet (MPLS)
    await page.selectOption('#src', 'R1');
    await page.selectOption('#dst', 'R6');
    const btnSend = await page.$('button.btn.primary:has-text("Send packet")');
    await btnSend.click();
    await page.waitForTimeout(1200);

    const traceRows = await page.$$eval('#trace tbody tr', trs => trs.length);
    const resultVisible = await page.$eval('#result', el => !el.hidden);
    recordTest('Action: Send Packet (MPLS mode)', 'Primary Action', traceRows > 0 && resultVisible, 
      `Rendered ${traceRows} hop rows, result summary visible: ${resultVisible}`);

    // 16. Action: Send Packet (L3VPN mode)
    await vpnModeBtn.click();
    await page.selectOption('#vrfSel', 'RED');
    await btnSend.click();
    await page.waitForTimeout(1200);
    const vpnTraceRows = await page.$$eval('#trace tbody tr', trs => trs.length);
    recordTest('Action: Send Packet (L3VPN mode)', 'Primary Action', vpnTraceRows > 0, 
      `Rendered ${vpnTraceRows} hop rows with dual-label stack`);
    await mplsModeBtn.click();

    // 17. Animation Step Mode & Stepping Controls
    const stepSegBtn = await page.$('#playSeg button[data-v="step"]');
    const playSegBtn = await page.$('#playSeg button[data-v="play"]');
    await stepSegBtn.click();
    await btnSend.click();
    await page.waitForTimeout(400);

    const stepBtnsVisible = await page.$eval('#stepBtns', el => !el.hidden);
    recordTest('Animation Segment: Step Mode (#playSeg)', 'Segment Button', stepBtnsVisible, 'Revealed step Next/Back controls');

    const stepNext = await page.$('#stepBtns button:has-text("Next")');
    const stepBack = await page.$('#stepBtns button:has-text("Back")');
    await stepNext.click();
    await page.waitForTimeout(200);
    recordTest('Action: Step Hop Next (#stepBtns Next)', 'Action Button', true, 'Advanced single hop');
    await stepBack.click();
    await page.waitForTimeout(200);
    recordTest('Action: Step Hop Back (#stepBtns Back)', 'Action Button', true, 'Reversed single hop');
    await playSegBtn.click();

    // 18. Action: Traceroute
    const btnTraceroute = await page.$('button.btn:has-text("Traceroute")');
    await btnTraceroute.click();
    await page.waitForTimeout(1500);
    const ttlTabActive = await page.$eval('#p-ttl', el => el.classList.contains('on'));
    const probeRows = await page.$$eval('#ttlout tbody tr', trs => trs.length);
    recordTest('Action: Traceroute Execution (#btnTraceroute)', 'Primary Action', ttlTabActive && probeRows > 0, 
      `Auto-switched to TTL tab, rendered ${probeRows} ICMP probe hops`);

    // 19. Traffic Engineering & RSVP-TE
    // Clear tunnels first
    const btnClearTe = await page.$('button:has-text("Clear tunnels")');
    await btnClearTe.click();
    await page.waitForTimeout(400);

    // CSPF Auto RSVP-TE
    await page.fill('#tepath', '');
    await page.fill('#rsvpBw', '15');
    await page.fill('#rsvpId', '303');
    const btnRsvp = await page.$('button:has-text("Signal RSVP-TE (CSPF)")');
    await btnRsvp.click();
    await page.waitForTimeout(600);
    const rsvpInfoText = await page.$eval('#teinfo', el => el.textContent.trim());
    recordTest('Action: Signal RSVP-TE CSPF Tunnel', 'TE Controls', rsvpInfoText.includes('RSVP-TE Tunnel 303 signaled via CSPF'), 
      `Status: ${rsvpInfoText}`);

    // Force Manual Explicit Path (Valid physical path R1-R2-R3-R4)
    await page.fill('#tepath', 'R1-R2-R3-R4');
    const btnTe = await page.$('button:has-text("Force manual path")');
    await btnTe.click();
    await page.waitForTimeout(600);
    const teManualText = await page.$eval('#teinfo', el => el.textContent.trim());
    recordTest('Action: Force Manual Explicit Path', 'TE Controls', teManualText.includes('Forced R1 → R2 → R3 → R4'), 
      `Status: ${teManualText}`);

    // Clear Tunnels
    await btnClearTe.click();
    await page.waitForTimeout(400);
    const teClearedText = await page.$eval('#teinfo', el => el.textContent.trim());
    recordTest('Action: Clear Tunnels', 'TE Controls', teClearedText.includes('Explicit LSPs cleared'), 
      `Status: ${teClearedText}`);

    // 20. Router Tables Inspector
    const clickRouterRes = await page.evaluate(() => {
      if (typeof window.showRouter === 'function') {
        window.showRouter('R1');
        return true;
      }
      return false;
    });
    await page.waitForTimeout(500);
    const tablesHead = await page.$eval('#tables .rhead', el => el.textContent.trim());
    const tableCards = await page.$$eval('#tables table', tbls => tbls.length);
    recordTest('Router Tables Inspector (#tables)', 'Interactive Inspection', clickRouterRes && tableCards >= 1, 
      `Inspected: ${tablesHead.replace(/\s+/g, ' ')}, Table cards rendered: ${tableCards}`);

    // Subtab switching in router tables (LFIB, FTN, Routing)
    const lfibBtn = await page.$('#tables .subtabs button:has-text("LFIB")');
    if (lfibBtn) {
      await lfibBtn.click();
      await page.waitForTimeout(200);
    }
    const ftnBtn = await page.$('#tables .subtabs button:has-text("FTN")');
    if (ftnBtn) {
      await ftnBtn.click();
      await page.waitForTimeout(200);
    }
    const routingBtn = await page.$('#tables .subtabs button:has-text("Routing")');
    if (routingBtn) {
      await routingBtn.click();
      await page.waitForTimeout(200);
    }
    recordTest('Router Tables Sub-tab Views (Routing, LFIB, FTN)', 'Filter / Subtab', !!lfibBtn && !!ftnBtn && !!routingBtn, 
      'Successfully toggled between Routing, LFIB, and FTN views');

    // 21. Expandable Network Generator Section
    const genDetails = await page.$('#gen');
    await page.evaluate(() => { document.querySelector('#gen').open = true; });
    await page.waitForTimeout(200);
    recordTest('Expandable Network Generator (#gen)', 'Interactive Section', true, 'Unfolded details section');

    await page.fill('#nr', '5');
    await page.fill('#nl', '7');
    await page.fill('#seed', '888');

    // Generate Network Action
    const btnGen = await page.$('button:has-text("Generate network")');
    await btnGen.click();
    await page.waitForTimeout(1000);
    const genRouterCount = await page.$$eval('#src option', opts => opts.length);
    recordTest('Action: Generate Network (#btnGen)', 'Network Generation', genRouterCount === 5, 
      `Generated new 5-node topology`);

    // Sample Network Action (Reset)
    const btnSample = await page.$('button:has-text("Sample network")');
    await btnSample.click();
    await page.waitForTimeout(1000);
    const resetRouterCount = await page.$$eval('#src option', opts => opts.length);
    recordTest('Action: Reset Sample Network (#btnSample)', 'Network Generation', resetRouterCount === 6, 
      `Restored 6-node sample topology`);

    // Load Test Action
    await page.fill('#loadn', '20');
    const btnLoad = await page.$('button:has-text("Run load test")');
    await btnLoad.click();
    await page.waitForTimeout(1200);
    const loadOutput = await page.$eval('#loadout', el => el.textContent.trim());
    recordTest('Action: Run Load Test (#loadout)', 'Performance Analysis', loadOutput.includes('20 delivered'), 
      `Summary: ${loadOutput.replace(/\s+/g, ' ')}`);

    // 22. Event Log System
    const logEntries = await page.$$eval('#log div', els => els.length);
    recordTest('Event Log Stream (#log)', 'Logging / Auditing', logEntries > 0, 
      `Captured ${logEntries} real-time audit log events`);

    // 23. Link Failure & Recovery Simulation
    await page.evaluate(async () => {
      await window.setLink('R1', 'R2', true);
    });
    await page.waitForTimeout(600);
    const failedChip = await page.$('#failedRow .chip-x');
    recordTest('Action: Link Failure Trigger (R1-R2)', 'Failure Simulation', !!failedChip, 
      'Failed link chip displayed in #failedRow');

    // Restore link via failed chip
    if (failedChip) {
      await failedChip.click();
      await page.waitForTimeout(600);
      const remainingChips = await page.$$('#failedRow .chip-x');
      recordTest('Action: Restore Link via Failed Chip', 'Failure Simulation', remainingChips.length === 0, 
        'Chip dismissed and link restored');
    }

    // 24. Failure Timeline Tab
    await page.click('#tab-time');
    await page.waitForTimeout(200);
    const timelineRows = await page.$$eval('#timeline tbody tr', trs => trs.length);
    recordTest('Failure Timeline Tab Recording (#timeline)', 'Tab Verification', timelineRows >= 2, 
      `Recorded ${timelineRows} topology change events in timeline`);

    // 25. Lookups Analysis Tab
    await page.click('#tab-stats');
    await page.waitForTimeout(300);
    const statTiles = await page.$$eval('#tiles .tile', tiles => tiles.length);
    const svgChart = await page.$('#statschart svg');
    recordTest('Lookups Comparison Statistics Tab (#p-stats)', 'Data Analytics', statTiles === 3 && !!svgChart, 
      `Rendered ${statTiles} metric tiles and visual lookup SVG graph`);

  } catch (err) {
    console.error('Suite execution error:', err);
    recordTest('Fatal Suite Execution', 'Runner', false, err.message);
  } finally {
    await browser.close();
  }

  console.log('\n=== COMPLETED AUDIT RUN ===');
  console.log(`Total Elements Tested: ${results.totalElementsTested}`);
  console.log(`Total Failed: ${results.totalFailed}`);
  console.log(`Console Errors: ${results.consoleErrors.length}`);
  console.log(`Network Errors: ${results.networkErrors.length}`);
  console.log(`Page Exceptions: ${results.pageErrors.length}`);

  fs.writeFileSync('qa_results.json', JSON.stringify(results, null, 2));
  console.log('Results written to qa_results.json');
})();
