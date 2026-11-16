let firmwareUploadProfile = {
    pio_ota_env: 'ota',
    pio_usb_env: 'pico_w',
    summary: '電流専用（ota）',
};

async function refreshFirmwareUploadProfile() {
    try {
        const res = await fetch('/api/firmware/upload-profile', { cache: 'no-store' });
        if (res.ok) {
            firmwareUploadProfile = await res.json();
        }
    } catch (_) {
        /* keep previous profile */
    }
    const el = document.getElementById('firmware-upload-profile');
    if (el) {
        el.textContent = firmwareUploadProfile.summary
            ? `次回 Flash/OTA: ${firmwareUploadProfile.summary}`
            : '';
    }
}

document.addEventListener('DOMContentLoaded', () => {
    loadFirmwares();
    loadFleet();
    loadPorts();
    loadWifiConfig();
    loadExperimentConfig();
    loadPhaseSequenceStatus();
    schedulePhaseSequencePoll();
    refreshFirmwareUploadProfile();

    const saveExperimentConfigBtn = document.getElementById('btn-save-experiment-config');
    if (saveExperimentConfigBtn) {
        saveExperimentConfigBtn.addEventListener('click', saveExperimentConfig);
    }
    const reloadExperimentConfigBtn = document.getElementById('btn-reload-experiment-config');
    if (reloadExperimentConfigBtn) {
        reloadExperimentConfigBtn.addEventListener('click', reloadExperimentConfig);
    }

    const saveWifiBtn = document.getElementById('btn-save-wifi');
    if (saveWifiBtn) {
        saveWifiBtn.addEventListener('click', saveWifiConfig);
    }
    
    document.getElementById('btn-batch-ota').addEventListener('click', async () => {
        await refreshFirmwareUploadProfile();
        const buildLine = firmwareUploadProfile.summary || firmwareUploadProfile.pio_ota_env;
        if (!confirm(
            `オンラインの全機体に一括 OTA します（順番処理）。\nビルド: ${buildLine}\n続行しますか？`
        )) return;
        
        try {
            const res = await fetch('/api/fleet');
            const data = await res.json();
            
            // Filter online agents with a valid IP
            const onlineIps = (data.agents || [])
                .filter(agent => agent.status === 'online' && agent.ip)
                .map(agent => agent.ip);
                
            if (onlineIps.length === 0) {
                alert("現在オンラインの機体がありません。");
                return;
            }
            
            startUpload("ota_batch", onlineIps.join(","));
            
        } catch(e) {
            alert("エラーが発生しました: " + e.message);
        }
    });
});

function setWifiStatus(text, kind = 'muted') {
    const statusEl = document.getElementById('wifi-config-status');
    const barEl = document.getElementById('wifi-status-bar');
    if (!statusEl) return;
    const colors = {
        ok: '#006e54',
        warn: '#806000',
        err: '#b00020',
        muted: '#626264',
        busy: '#0017c1',
    };
    const backgrounds = {
        ok: 'rgba(52, 211, 153, 0.12)',
        warn: 'rgba(251, 191, 36, 0.12)',
        err: 'rgba(248, 113, 113, 0.12)',
        busy: 'rgba(96, 165, 250, 0.12)',
        muted: 'rgba(148, 163, 184, 0.08)',
    };
    const borders = {
        ok: '1px solid rgba(52, 211, 153, 0.45)',
        warn: '1px solid rgba(251, 191, 36, 0.45)',
        err: '1px solid rgba(248, 113, 113, 0.45)',
        busy: '1px solid rgba(96, 165, 250, 0.45)',
        muted: '1px solid rgba(148, 163, 184, 0.25)',
    };
    statusEl.textContent = text;
    statusEl.style.color = colors[kind] || colors.muted;
    statusEl.style.fontWeight = kind === 'ok' ? '600' : 'normal';
    if (barEl) {
        barEl.style.display = text ? 'block' : 'none';
        barEl.style.background = backgrounds[kind] || backgrounds.muted;
        barEl.style.border = borders[kind] || borders.muted;
    }
}

async function loadWifiConfig() {
    const ssidEl = document.getElementById('wifi-ssid');
    const passEl = document.getElementById('wifi-password');
    if (!ssidEl) {
        setWifiStatus('Wi-Fi 設定 UI が見つかりません — ページを強制再読込 (Cmd+Shift+R)', 'err');
        return;
    }
    setWifiStatus('Wi-Fi 設定を読込中…', 'busy');
    try {
        const res = await fetch('/api/fleet/wifi_config');
        if (!res.ok) {
            setWifiStatus('API 未対応 — Fleet Manager を再起動', 'warn');
            return;
        }
        const data = await res.json();
        ssidEl.value = data.ssid || '';
        passEl.value = data.password || '';
        if (data.source === 'saved') {
            const when = data.saved_at ? ` (${data.saved_at})` : '';
            setWifiStatus(`✓ 保存済: ${data.ssid}${when}`, 'ok');
        } else if (data.source === 'pico_robot') {
            setWifiStatus(`読込のみ: ${data.ssid} — 保存を押してください`, 'warn');
        } else {
            setWifiStatus('未設定 — SSID/パスワードを入力して保存', 'warn');
        }
    } catch (e) {
        console.error('Failed to load WiFi config:', e);
        setWifiStatus('読込失敗', 'err');
    }
}

async function saveWifiConfig() {
    const btn = document.getElementById('btn-save-wifi');
    const ssid = document.getElementById('wifi-ssid')?.value?.trim();
    const password = document.getElementById('wifi-password')?.value ?? '';
    if (!ssid) {
        setWifiStatus('SSID を入力してください', 'warn');
        return;
    }
    if (btn) {
        btn.disabled = true;
        btn.textContent = '保存中…';
    }
    setWifiStatus('保存中…', 'busy');
    try {
        const res = await fetch('/api/fleet/wifi_config', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ssid, password }),
        });
        if (!res.ok) {
            let detail = `HTTP ${res.status}`;
            try {
                const err = await res.json();
                detail = err.detail || detail;
            } catch (_) {}
            if (res.status === 404 || res.status === 405) {
                detail = 'API 未対応 — ./start_dashboard.sh で再起動してください';
            }
            throw new Error(detail);
        }
        const data = await res.json();
        const when = data.saved_at ? ` (${data.saved_at})` : '';
        setWifiStatus(`✓ 保存しました: ${data.ssid}${when}`, 'ok');
    } catch (e) {
        setWifiStatus(`✗ 保存失敗: ${e.message}`, 'err');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = '保存';
        }
    }
}

function getWifiPayload() {
    const ssid = document.getElementById('wifi-ssid')?.value?.trim() || '';
    const password = document.getElementById('wifi-password')?.value ?? '';
    return { wifi_ssid: ssid, wifi_password: password };
}

async function loadFirmwares() {
    try {
        const res = await fetch('/api/fleet/firmwares');
        const data = await res.json();
        const select = document.getElementById('firmware-select');
        if (select && data.firmwares) {
            select.innerHTML = '';
            data.firmwares.forEach(fw => {
                const option = document.createElement('option');
                option.value = fw;
                option.textContent = fw;
                // Auto-select pico_robot if present
                if (fw === 'pico_robot') option.selected = true;
                select.appendChild(option);
            });
        }
    } catch (e) {
        console.error('Failed to load firmwares:', e);
    }
}

let lastFleetRenderSignature = '';

function fleetTelemetryBucket(value, decimals = 2) {
    if (value === undefined || value === null) return null;
    const n = Number(value);
    if (!Number.isFinite(n)) return null;
    const scale = 10 ** decimals;
    return Math.round(n * scale) / scale;
}

// Load fleet registry
async function loadFleet(silent = false) {
    const list = document.getElementById('fleet-list');
    if (!silent) {
        list.innerHTML = '<div class="loader"></div>';
    }
    
    try {
        const [fleetRes, usbRes] = await Promise.all([
            fetch('/api/fleet'),
            fetch('/api/fleet/usb_devices')
        ]);
        const data = await fleetRes.json();
        const usbData = await usbRes.json();
        
        const usbUids = usbData.usb_uids || [];

        const fleetSignature = JSON.stringify({
            agents: (data.agents || []).map((a) => ({
                id: a.id,
                ip: a.ip,
                status: a.status,
                kappa: fleetTelemetryBucket(a.kappa, 2),
                omega: fleetTelemetryBucket(a.omega, 3),
                params: a.params,
                volt: fleetTelemetryBucket(a.volt, 2),
                src: a.src,
                zmode: a.zmode,
            })),
            usb: usbUids,
        });
        if (silent && fleetSignature === lastFleetRenderSignature) {
            return;
        }
        lastFleetRenderSignature = fleetSignature;
        
        const newHtml = document.createElement('div');
        if (!data.agents || data.agents.length === 0) {
            list.innerHTML = '<div class="empty-state">ロボットが登録されていません。</div>';
            document.getElementById('global-fleet-status').innerHTML = '<div style="font-size: 0.8rem; color: var(--text-muted);">モジュールなし</div>';
            return;
        }
        
        let miniStatusHtml = '';

        data.agents.forEach(agent => {
            const hasIp = agent.ip && agent.ip !== 'null';
            const isOnline = agent.status === 'online';
            const isUsbConnected = usbUids.includes(agent.uid.toUpperCase());
            
            // Build mini status for header
            miniStatusHtml += `
                <div class="fm-agent-status ${isOnline ? 'fm-agent-online' : ''}" onclick="document.getElementById('card-${agent.id}').scrollIntoView({behavior: 'smooth', block: 'center'})" title="ID ${agent.id}：${isOnline ? 'OTA接続中' : 'OTA未接続'}" style="cursor:pointer;display:flex;align-items:center;gap:0.4rem;">
                    <span class="fm-agent-id">ID:${agent.id}</span>
                    <span class="fm-link-state fm-link-icon ${isUsbConnected ? 'fm-usb-connected' : 'fm-disconnected'}" role="img" aria-label="${isUsbConnected ? 'USB接続中' : 'USB未接続'}" title="${isUsbConnected ? 'USB接続中' : 'USB未接続'}">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12 20V4m-3 3 3-3 3 3M12 15l-5-4V8m5 5 5-4V6"/><circle cx="12" cy="20" r="1.4"/><circle cx="7" cy="7" r="1.2"/><path d="M15.5 3.5h3v3h-3z"/></svg>
                    </span>
                    <span class="fm-link-state fm-link-icon ${isOnline ? 'fm-ota-connected' : 'fm-disconnected'}" role="img" aria-label="${isOnline ? 'OTA接続中' : 'OTA未接続'}" title="${isOnline ? 'OTA接続中' : 'OTA未接続'}">
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3 8a15 15 0 0 1 18 0M6 12a10 10 0 0 1 12 0M9 16a5 5 0 0 1 6 0"/><circle cx="12" cy="20" r="1" fill="currentColor" stroke="none"/></svg>
                    </span>
                </div>
            `;

            const statusClass = isOnline ? 'online' : '';
            const statusText = isOnline ? 'Wi-Fi接続済' : 'オフライン';

            const card = document.createElement('div');
            card.className = 'device-card';
            card.id = `card-${agent.id}`;

            // Sync gains actually in effect on the robot (flex-sync firmware only).
            // Underwater runs have no USB serial, so this is the only pre-START check
            // that the robot picked up the YAML values rather than firmware defaults.
            let syncParamsHtml = '';
            if (agent.kappa !== undefined && agent.kappa !== null) {
                const loaded = agent.params === 1;
                const col = loaded ? '#006e54' : '#806000';
                const omegaPi = (agent.omega / Math.PI).toFixed(2);
                const srcLabel = agent.src === 1 ? '電流' : '曲げ';
                const srcCol = agent.src === 1 ? '#eb6834' : '#1baf7a';
                const currentOnlyLabel = agent.mode === 'current_only' && agent.flex_used === 0
                    ? '<span style="color:#006e54; font-weight:600;">FLEX OFF</span>'
                    : '<span style="color:#b00020; font-weight:600;">FLEX CHECK</span>';
                syncParamsHtml = `
                    <div style="margin-top: 0.5rem; display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; font-size: 0.8rem; background: rgba(255,255,255,0.03); border: 1px solid ${col}44; border-left: 3px solid ${col}; border-radius: 6px; padding: 0.4rem 0.6rem;">
                        <span style="color:${col}; font-weight:600;">${loaded ? 'PARAMS OK' : 'DEFAULTS'}</span>
                        <span style="color:${srcCol}; font-weight:600;">s = ${srcLabel}</span>
                        ${currentOnlyLabel}
                        <span style="color:${(phaseSequenceExpectedKappa !== null && Math.abs(agent.kappa - phaseSequenceExpectedKappa) > 0.01) ? '#b00020' : '#1a1a1c'};">κ = <b>${agent.kappa.toFixed(2)}</b>${(phaseSequenceExpectedKappa !== null && Math.abs(agent.kappa - phaseSequenceExpectedKappa) > 0.01) ? ` <span style="color:#806000;">(要 ${phaseSequenceExpectedKappa.toFixed(2)})</span>` : ''}</span>
                        <span style="color:#1a1a1c;">ω = <b>${agent.omega.toFixed(3)}</b> <span style="color:#626264;">(${omegaPi}π)</span></span>
                        ${loaded ? '' : '<span style="color:#806000;">YAML未取得 — OTA/再起動後に停止状態で待機</span>'}
                    </div>
                `;
            }

            let batteryHtml = '';
            if (agent.volt !== undefined && agent.volt !== null) {
                if (agent.volt < 0) {
                    // I2C sensor not found
                    batteryHtml = `
                        <div style="display: flex; align-items: center; gap: 0.3rem; font-size: 0.75rem; font-weight: 500; color: #626264; background: rgba(255,255,255,0.05); padding: 0.2rem 0.6rem; border-radius: 1rem; border: 1px dashed rgba(255,255,255,0.2);">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                <circle cx="12" cy="12" r="10"></circle>
                                <line x1="12" y1="8" x2="12" y2="12"></line>
                                <line x1="12" y1="16" x2="12.01" y2="16"></line>
                            </svg>
                            断線 (I2C通信エラー)
                        </div>
                    `;
                } else if (agent.volt === 0.0) {
                    // Sensor alive but battery unplugged
                    batteryHtml = `
                        <div style="display: flex; align-items: center; gap: 0.3rem; font-size: 0.75rem; font-weight: 500; color: #b00020; background: rgba(239,68,68,0.1); padding: 0.2rem 0.6rem; border-radius: 1rem; border: 1px solid rgba(239,68,68,0.3);">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path>
                                <line x1="12" y1="9" x2="12" y2="13"></line>
                                <line x1="12" y1="17" x2="12.01" y2="17"></line>
                            </svg>
                            電池未接続 (0.00V)
                        </div>
                    `;
                } else {
                    const pct = Math.max(0, Math.min(100, Math.round((agent.volt - 3.2) / (4.2 - 3.2) * 100)));
                    let batColor = '#006e54'; // green
                    if (pct < 20) batColor = '#b00020'; // red
                    else if (pct < 50) batColor = '#806000'; // orange
                    
                    batteryHtml = `
                        <div style="display: flex; align-items: center; gap: 0.3rem; font-size: 0.75rem; font-weight: 500; color: ${batColor}; background: rgba(255,255,255,0.05); padding: 0.2rem 0.6rem; border-radius: 1rem; border: 1px solid rgba(255,255,255,0.1);">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                                <rect x="2" y="7" width="16" height="10" rx="2" ry="2"></rect>
                                <line x1="22" y1="11" x2="22" y2="13"></line>
                            </svg>
                            ${pct}% (${agent.volt.toFixed(2)}V)
                        </div>
                    `;
                }
            }

            card.innerHTML = `
                <div class="device-info" style="display: flex; justify-content: space-between; align-items: flex-start;">
                    <div>
                        <div style="display: flex; justify-content: space-between; align-items: center; margin: 0 0 0.4rem 0;">
                            <h3 style="margin: 0; font-size: 1.1rem; white-space: nowrap;">ID: ${agent.id} | ${agent.hostname}</h3>
                        </div>
                        <div style="font-size: 0.85rem; color: var(--text-muted); line-height: 1.4;">
                            <div>UID: ${agent.uid}</div>
                            <div>IP: ${hasIp ? agent.ip : 'Not Assigned'}</div>
                        </div>
                    </div>
                    ${batteryHtml}
                </div>
                ${syncParamsHtml}
                <div style="width: 100%;">
                    <div class="fm-device-connections" style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-top: 0.2rem;">
                        
                        <!-- Column 1: USB (Wired) -->
                        <div style="background: rgba(255,255,255,0.02); border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; padding: 0.75rem; display: flex; flex-direction: column; gap: 0.6rem;">
                            <div class="fm-connection-heading" style="display: flex; justify-content: space-between; align-items: center;">
                                <div style="font-size: 0.75rem; color: #626264; font-weight: 600; letter-spacing: 0.05em;">USB (WIRED)</div>
                                <div style="display: flex; align-items: center; gap: 0.3rem; font-size: 0.7rem; color: ${isUsbConnected ? '#006e54' : '#6b7280'}; font-weight: 500;">
                                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background-color: ${isUsbConnected ? '#006e54' : '#4b5563'}; box-shadow: ${isUsbConnected ? '0 0 6px rgba(16,185,129,0.8)' : 'none'};"></span>
                                    ${isUsbConnected ? 'Connected' : 'Offline'}
                                </div>
                            </div>
                            <button class="btn" style="background: #006e54; color: white; padding: 0.4rem 0.5rem; font-size: 0.8rem; border: none;" onclick="startUpload('usb', 'auto')" ${!isUsbConnected ? 'disabled' : ''}>Flash Firmware</button>
                            <button class="btn" style="background: transparent; border: 1px solid #006e54; color: #006e54; padding: 0.4rem 0.5rem; font-size: 0.8rem;" onclick="testServoUsb('${agent.uid}')" ${!isUsbConnected ? 'disabled' : ''}>Test Servo</button>
                        </div>

                        <!-- Column 2: Wi-Fi (OTA) -->
                        <div style="background: rgba(255,255,255,0.02); border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; padding: 0.75rem; display: flex; flex-direction: column; gap: 0.6rem;">
                            <div class="fm-connection-heading" style="display: flex; justify-content: space-between; align-items: center;">
                                <div style="font-size: 0.75rem; color: #626264; font-weight: 600; letter-spacing: 0.05em;">Wi-Fi (OTA)</div>
                                <div style="display: flex; align-items: center; gap: 0.3rem; font-size: 0.7rem; color: ${isOnline ? '#0017c1' : '#6b7280'}; font-weight: 500;">
                                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background-color: ${isOnline ? '#0017c1' : '#4b5563'}; box-shadow: ${isOnline ? '0 0 6px rgba(59,130,246,0.8)' : 'none'};"></span>
                                    ${isOnline ? 'Connected' : (hasIp ? 'Offline (IP保持)' : 'Offline')}
                                </div>
                            </div>
                            <button class="btn" style="background: #0017c1; color: white; padding: 0.4rem 0.5rem; font-size: 0.8rem; border: none;" onclick="startUpload('ota', '${agent.ip}')" ${!isOnline ? 'disabled' : ''}>Flash Firmware</button>
                            <button class="btn" style="background: transparent; border: 1px solid #0017c1; color: #0017c1; padding: 0.4rem 0.5rem; font-size: 0.8rem;" onclick="testServo(${agent.id}, '${agent.ip}')" ${!isOnline ? 'disabled' : ''}>Test Servo</button>
                        </div>
                        
                    </div>
                </div>
            `;
            newHtml.appendChild(card);
        });
        
        // Sort the registry cards only. Header badges keep their existing order.
        const connectedIds = new Set(data.agents
            .filter(agent => agent.status === 'online' || usbUids.includes(String(agent.uid || '').toUpperCase()))
            .map(agent => Number(agent.id)));
        const sortedCards = Array.from(newHtml.children).sort((left, right) => {
            const leftId = Number(left.id.replace('card-', ''));
            const rightId = Number(right.id.replace('card-', ''));
            return Number(connectedIds.has(rightId)) - Number(connectedIds.has(leftId)) || leftId - rightId;
        });
        const registryItems = [];
        let previousConnected = null;
        for (const card of sortedCards) {
            const connected = connectedIds.has(Number(card.id.replace('card-', '')));
            if (previousConnected === true && !connected) {
                const divider = document.createElement('hr');
                divider.className = 'fm-connection-divider';
                divider.setAttribute('aria-label', '接続中と未接続の区切り');
                registryItems.push(divider);
            }
            registryItems.push(card);
            previousConnected = connected;
        }
        newHtml.replaceChildren(...registryItems);
        list.innerHTML = newHtml.innerHTML;
        document.getElementById('global-fleet-status').innerHTML = miniStatusHtml;
    } catch (err) {
        if (!silent) {
            list.innerHTML = `<div class="empty-state" style="color: #b00020;">台帳の読み込みに失敗しました: ${err}</div>`;
        }
    }
}

// Auto-refresh fleet every 5 seconds if the tab is visible
setInterval(() => {
    const tabFleet = document.getElementById('tab-fleet');
    if (!document.hidden && tabFleet.style.display !== 'none') {
        loadFleet(true);
    }
}, 5000);

// Load USB ports
async function loadPorts() {
    const select = document.getElementById('port-select');
    try {
        const res = await fetch('/api/ports');
        const ports = await res.json();
        
        select.innerHTML = '<option value="">ポートを選択...</option>';
        ports.forEach(p => {
            const opt = document.createElement('option');
            opt.value = p.device;
            opt.textContent = `${p.device} - ${p.description}`;
            select.appendChild(opt);
        });
    } catch (err) {
        console.error("Failed to load ports", err);
    }
}

// Scan USB port
document.getElementById('btn-scan').addEventListener('click', async () => {
    const port = document.getElementById('port-select').value;
    if (!port) return alert("USBポートを選択してください");

    const btn = document.getElementById('btn-scan');
    btn.innerHTML = '<div class="loader"></div> スキャン中...';
    btn.disabled = true;

    const resultDiv = document.getElementById('scan-result');
    resultDiv.style.display = 'block';
    resultDiv.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem;">シリアルポートを監視中...</p>';

    try {
        const res = await fetch(`/api/discover?port=${encodeURIComponent(port)}`);
        const data = await res.json();
        
        if (data.status === 'unregistered') {
            resultDiv.innerHTML = `
                <div style="background: rgba(16,185,129,0.1); border: 1px solid var(--accent-green); padding: 1rem; border-radius: 8px; margin-bottom: 1rem;">
                    <p style="color: var(--accent-green); margin-bottom: 0.5rem; font-weight: 500;">✓ 未登録のボードを検出しました</p>
                    <p style="font-family: monospace; font-size: 0.85rem;">UID: ${data.uid}</p>
                </div>
                
                <div class="form-group">
                    <label>割り当てる機体番号 (ID) (例: 8)</label>
                    <input type="number" id="reg-id" placeholder="8">
                </div>
                <div class="form-group">
                    <label>ホスト名</label>
                    <input type="text" id="reg-host" placeholder="robot-08">
                </div>
                
                <button class="btn btn-primary" style="width: 100%;" onclick="registerDevice('${data.uid}')">
                    台帳に登録する
                </button>
            `;
        } else if (data.status === 'registered') {
            resultDiv.innerHTML = `
                <div style="background: rgba(59,130,246,0.1); border: 1px solid var(--accent-blue); padding: 1rem; border-radius: 8px;">
                    <p style="color: var(--accent-blue); font-weight: 500;">すでに登録済みのデバイスです</p>
                    <p style="font-size: 0.85rem; margin-top: 0.5rem; margin-bottom: 0;">現在の機体番号 (ID): ${data.agent_id}</p>
                    
                    <div style="margin-top: 1rem; padding-top: 1rem; border-top: 1px solid rgba(255,255,255,0.1);">
                        <label style="font-size: 0.85rem; color: #626264;">機体番号を変更する</label>
                        <div style="display: flex; gap: 0.5rem; margin-top: 0.5rem;">
                            <input type="number" id="change-id-val" placeholder="新ID" style="width: 80px; background: rgba(0,0,0,0.2); border: 1px solid var(--border-light); color: white; border-radius: 4px; padding: 0.5rem;">
                            <button class="btn btn-primary" onclick="changeDeviceId('${data.uid}', '${port}')">変更して書き込み</button>
                        </div>
                    </div>

                    <button class="btn btn-usb" style="margin-top: 1rem; width: 100%;" onclick="startUpload('usb', '${port}')">
                        現在のIDのまま有線書き込み (USB)
                    </button>
                </div>
            `;
        } else {
            resultDiv.innerHTML = `
                <div style="color: #b00020; margin-bottom: 0.5rem; font-size: 0.9rem;">
                    ⚠️ 新規ロボットのUIDを検出できませんでした。（既に稼働中の機体は無言になるためここでは検出されません）
                </div>
                <div style="font-size: 0.8rem; color: var(--text-muted); margin-bottom: 0.8rem;">
                    もしこのポートに繋がっているのが登録済みの機体であれば、下のリストの各カードから書き込んでください。<br>
                    ※それでもここで強制的に上書きしたい場合は以下のボタンを押してください。
                </div>
                <button class="btn" style="background: transparent; border: 1px solid #b00020; color: #b00020; width: 100%;" onclick="startUpload('usb', '${port}')">
                    強制的に上書き書き込みを実行 (非推奨)
                </button>
            `;
        }
    } catch (err) {
        resultDiv.innerHTML = `<p style="color: #b00020; font-size: 0.85rem;">エラー: ${err}</p>`;
    } finally {
        btn.innerHTML = 'ポートをスキャン';
        btn.disabled = false;
    }
});

// Register Device
async function registerDevice(uid, force = false) {
    const idVal = document.getElementById('reg-id').value;
    const hostVal = document.getElementById('reg-host').value;

    if (!idVal || !hostVal) return alert("すべての項目を入力してください");

    try {
        const res = await fetch('/api/fleet/add', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                id: parseInt(idVal),
                uid: uid,
                hostname: hostVal,
                force: force
            })
        });

        if (!res.ok) {
            const err = await res.json();
            if (res.status === 409) {
                if (confirm(err.detail)) {
                    return registerDevice(uid, true);
                } else {
                    return; // user cancelled
                }
            }
            throw new Error(err.detail);
        }

        alert("登録が完了しました！");
        document.getElementById('scan-result').style.display = 'none';
        loadFleet();
        
    } catch (err) {
        alert("登録に失敗しました: " + err.message);
    }
}

// Change Device ID
async function changeDeviceId(uid, port) {
    const newIdVal = document.getElementById('change-id-val').value;
    if (!newIdVal) return alert("新しいIDを入力してください");

    try {
        const res = await fetch('/api/fleet/change_id', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                uid: uid,
                new_id: parseInt(newIdVal)
            })
        });

        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.detail);
        }

        alert("IDの変更が完了しました！続いて有線書き込みを開始します。");
        document.getElementById('scan-result').style.display = 'none';
        loadFleet();
        startUpload('usb', port);
        
    } catch (err) {
        alert("IDの変更に失敗しました: " + err.message);
    }
}

// Test Servo
async function testServo(agent_id, ip) {
    try {
        const res = await fetch('/api/fleet/test_servo', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ agent_id, ip })
        });
        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.detail);
        }
        // Success (silently)
    } catch (err) {
        alert("テスト信号の送信に失敗しました: " + err.message);
    }
}

// Test Servo (USB)
async function testServoUsb(uid) {
    try {
        const res = await fetch('/api/fleet/test_servo_usb', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ uid })
        });
        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.detail);
        }
        // Success (silently)
    } catch (err) {
        alert("テスト信号の送信に失敗しました: " + err.message);
    }
}

function appendFleetTerminalLine(text, color = '#a5b4fc') {
    const terminal = document.getElementById('terminal');
    if (!terminal) return;
    const line = document.createElement('div');
    line.className = 'terminal-line';
    line.style.color = color;
    line.textContent = text;
    terminal.appendChild(line);
    while (terminal.children.length > 200) {
        terminal.removeChild(terminal.firstChild);
    }
    terminal.scrollTop = terminal.scrollHeight;
}

// Upload Firmware (WebSocket)
let ws = null;
async function startUpload(target, value) {
    await refreshFirmwareUploadProfile();
    const terminal = document.getElementById('terminal');
    terminal.innerHTML = '';
    
    function logToTerminal(msg) {
        const line = document.createElement('div');
        line.className = 'terminal-line';
        line.style.color = '#806000'; // Amber for debug
        line.textContent = '[DEBUG] ' + msg;
        terminal.appendChild(line);
        terminal.scrollTop = terminal.scrollHeight;
    }
    
    logToTerminal('startUpload called with target=' + target + ', value=' + value);

    if (ws) {
        logToTerminal('Closing existing ws connection...');
        ws.close();
    }

    // Reset and show progress bar
    const progressContainer = document.getElementById('upload-progress-container');
    const progressBar = document.getElementById('upload-progress-bar');
    const progressText = document.getElementById('upload-status-text');
    const progressPercent = document.getElementById('upload-percent');
    
    if (progressContainer) {
        progressBar.style.width = '0%';
        progressBar.style.background = 'var(--accent-blue)'; // Reset color to blue
        progressText.innerText = 'Initializing...';
        progressText.style.color = '#1a1a1c';
        progressPercent.innerText = '0%';
        progressPercent.style.color = '#1a1a1c';
        logToTerminal('Progress UI reset');
    }
    
    const wsUrl = `ws://${window.location.host}/ws/upload`;
    logToTerminal('Connecting to ' + wsUrl + ' ...');
    
    try {
        ws = new WebSocket(wsUrl);
    } catch (e) {
        logToTerminal('WebSocket creation failed: ' + e);
        return;
    }
    
    ws.onopen = () => {
        logToTerminal('WebSocket connected! Sending data...');
        const fwSelect = document.getElementById('firmware-select');
        const firmware = fwSelect ? fwSelect.value : 'pico_robot';
        const payload = { target, value, firmware, ...getWifiPayload() };
        if (target === 'ota' || target === 'ota_batch') {
            payload.pio_env = firmwareUploadProfile.pio_ota_env || 'ota';
            logToTerminal('pio_env=' + payload.pio_env);
        } else if (target === 'usb') {
            payload.pio_usb_env = firmwareUploadProfile.pio_usb_env || 'pico_w';
            logToTerminal('pio_usb_env=' + payload.pio_usb_env);
        }
        ws.send(JSON.stringify(payload));
        logToTerminal('Data sent.');
    };
    
    ws.onerror = (error) => {
        logToTerminal('WebSocket error occurred!');
        console.error(error);
    };
    
    ws.onmessage = (event) => {
        const text = event.data;
        const line = document.createElement('div');
        line.className = 'terminal-line';
        line.textContent = text;
        
        // Parse progress
        if (progressContainer) {
            const progressMatch = text.match(/(?:Loading into Flash|Verifying Flash|Uploading):.*?(\d+)%/);
            if (progressMatch) {
                const percent = progressMatch[1];
                progressBar.style.width = percent + '%';
                progressPercent.innerText = percent + '%';
                if (text.includes('Verifying')) {
                    progressText.innerText = 'Verifying...';
                } else {
                    progressText.innerText = 'Flashing...';
                }
            }
            
            if (text.includes('SUCCESS') || text.includes('成功')) {
                progressBar.style.background = '#006e54'; // Green
                progressText.innerText = 'Success!';
                progressText.style.color = '#006e54';
                progressBar.style.width = '100%';
                progressPercent.innerText = '100%';
                progressPercent.style.color = '#006e54';
            } else if (text.includes('ERROR') || text.includes('FAILED')) {
                progressBar.style.background = '#b00020'; // Red
                progressText.innerText = 'Error!';
                progressText.style.color = '#b00020';
                progressPercent.style.color = '#b00020';
            }
        }

        terminal.appendChild(line);
        terminal.scrollTop = terminal.scrollHeight;
    };

    ws.onclose = (event) => {
        logToTerminal('WebSocket closed with code: ' + event.code + ', reason: ' + event.reason);
        const line = document.createElement('div');
        line.className = 'terminal-line';
        line.style.color = '#626264';
        line.textContent = '--- 通信終了 ---';
        terminal.appendChild(line);
        terminal.scrollTop = terminal.scrollHeight;
    };
}

// --- Global Command ---
async function readApiError(res) {
    const text = await res.text();
    try {
        const data = JSON.parse(text);
        return data.detail || text || `HTTP ${res.status}`;
    } catch (_) {
        return text || `HTTP ${res.status}`;
    }
}

async function sendGlobalCommand(cmd) {
    try {
        const res = await fetch('/api/fleet/command', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ command: cmd })
        });
        if (!res.ok) {
            throw new Error(await readApiError(res));
        }
        const data = await res.json();
        appendFleetTerminalLine(
            `[CMD] ${cmd} OK — online=${data.unicast_targets} seq=${data.sequence?.status || 'n/a'}`,
            '#006e54'
        );
        const seq = data.sequence;
        if (cmd === 'STOP' && seq?.status === 'waiting_for_logs') {
            setExperimentConfigStatus('STOP ALL: ログ一括転送を開始しました', 'busy');
        } else if (cmd === 'STOP' && seq?.message) {
            setExperimentConfigStatus(`STOP ALL: ${seq.message}`, 'ok');
        }
        const seqMsg = data.sequence?.message || data.sequence?.status || '';
        setExperimentConfigStatus(
            `${cmd} 送信 OK（online=${data.unicast_targets}）${seqMsg ? ' — ' + seqMsg : ''}`,
            'ok'
        );
    } catch (err) {
        setExperimentConfigStatus(`STOP/START 失敗: ${err.message}`, 'error');
        alert("コマンド送信に失敗しました: " + err.message);
    }
}

function setExperimentConfigStatus(text, kind = 'muted') {
    const el = document.getElementById('experiment-config-status');
    if (!el) return;
    const colors = { ok: '#006e54', warn: '#806000', err: '#b00020', muted: '#626264', busy: '#0017c1' };
    el.textContent = text;
    el.style.color = colors[kind] || colors.muted;
}

function applyExperimentConfigToForm(data) {
    const el = document.getElementById('experiment-z-mode');
    if (el && data.z_mode) el.value = data.z_mode;
}

async function loadExperimentConfig() {
    try {
        const res = await fetch('/api/experiment/config', { cache: 'no-store' });
        if (!res.ok) throw new Error(await readApiError(res));
        const data = await res.json();
        applyExperimentConfigToForm(data);
        const kappaLine = Number.isFinite(Number(data.kappa))
            ? `シーケンス κ=${Number(data.kappa).toFixed(2)}`
            : '';
        if (data.kappa_yaml_aligned === false) {
            setExperimentConfigStatus(
                `${kappaLine} — sync YAML κ=${Number(data.sync_yaml_kappa).toFixed(2)} と不一致（「設定を再読込」）`,
                'warn',
            );
        } else {
            setExperimentConfigStatus(`読込: PRC=${data.z_mode || '—'}${kappaLine ? `, ${kappaLine}` : ''}`, 'ok');
        }
    } catch (err) {
        setExperimentConfigStatus(`設定読込失敗: ${err.message}`, 'err');
    }
}

async function reloadExperimentConfig() {
    const button = document.getElementById('btn-reload-experiment-config');
    try {
        if (button) {
            button.disabled = true;
            button.textContent = '読込中…';
        }
        setExperimentConfigStatus('YAML を再読込中…', 'busy');
        const res = await fetch('/api/experiment/reload', { method: 'POST', cache: 'no-store' });
        if (!res.ok) throw new Error(await readApiError(res));
        const data = await res.json();
        applyExperimentConfigToForm(data);
        setExperimentConfigStatus(data.message || '再読込しました', 'ok');
        await loadPhaseSequenceStatus();
    } catch (err) {
        setExperimentConfigStatus(`再読込失敗: ${err.message}`, 'err');
    } finally {
        if (button) {
            button.disabled = false;
            button.textContent = '設定を再読込';
        }
    }
}

async function saveExperimentConfig() {
    const button = document.getElementById('btn-save-experiment-config');
    try {
        const payload = {
            z_mode: document.getElementById('experiment-z-mode')?.value || 'zopt',
        };
        if (button) {
            button.disabled = true;
            button.textContent = '保存中…';
        }
        setExperimentConfigStatus('PRC を保存中…', 'busy');
        const res = await fetch('/api/experiment/config', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        if (!res.ok) throw new Error(await readApiError(res));
        const data = await res.json();
        applyExperimentConfigToForm(data);
        setExperimentConfigStatus('保存しました。ロボットを再起動してください', 'ok');
        await loadPhaseSequenceStatus();
    } catch (err) {
        setExperimentConfigStatus(`保存失敗: ${err.message}`, 'err');
    } finally {
        if (button) {
            button.disabled = false;
            button.textContent = 'PRC を保存';
        }
    }
}

// --- Automatic experiment sequence ---
const phaseSequenceActiveStates = new Set([
    'preparing', 'arming', 'armed', 'running', 'running_autonomous', 'waiting_for_logs', 'stopping', 'error'
]);
const phaseSequenceBlockStartStates = new Set([
    ...phaseSequenceActiveStates,
    'awaiting_upload',
]);
let phaseSequenceAgentIds = [11, 12];
let phaseSequenceReferenceId = 12;
let phaseSequencePartnerId = 11;
let phaseSequenceType = 'phase_sweep';
let phaseSequenceExpectedKappa = null;
let phaseSequenceConfirmHint =
    '開始予約後20 s以内に水中へ入れ、電池・防水を確認してください。（最初の動作は30 s後、各試行前に10 s停止、全行程約7分20秒）';
let phaseSequenceLastStatus = 'idle';
let phaseSequencePollTimer = null;

function phaseSequencePollIntervalMs() {
    const tabMonitor = document.getElementById('tab-monitor');
    const onMonitor = tabMonitor && tabMonitor.style.display !== 'none';
    const activeLike =
        phaseSequenceActiveStates.has(phaseSequenceLastStatus) ||
        phaseSequenceLastStatus === 'preparing' ||
        phaseSequenceLastStatus === 'armed';
    if (activeLike) return 1000;
    if (onMonitor) return 3000;
    return 8000;
}

function schedulePhaseSequencePoll() {
    if (phaseSequencePollTimer) {
        clearTimeout(phaseSequencePollTimer);
    }
    phaseSequencePollTimer = setTimeout(async () => {
        await loadPhaseSequenceStatus();
        schedulePhaseSequencePoll();
    }, phaseSequencePollIntervalMs());
}

function renderSequenceParameterView(container, data) {
    const view = data.parameter_view;
    const signature = JSON.stringify([view, data.parameter_readback]);
    if (container.dataset.signature === signature) return;
    container.dataset.signature = signature;
    container.replaceChildren();
    const status = document.createElement('p');
    status.className = 'fm-parameter-readback';
    status.textContent = data.parameter_readback?.label || '読戻し待ち';
    status.dataset.state = data.parameter_readback?.state || 'unknown';
    if (data.parameter_readback?.detail) status.title = data.parameter_readback.detail;
    container.append(status);
    if (!view) return;
    const table = document.createElement('table'); table.className = 'fm-parameter-table';
    const head = table.createTHead().insertRow();
    for (const text of ['項目', '設定', ...view.agents.map(a => a.label)]) {
        const th = document.createElement('th'); th.scope='col'; th.textContent=text; head.append(th);
    }
    const body = table.createTBody();
    for (const item of view.rows) {
        const row = body.insertRow(); const th=document.createElement('th'); th.scope='row'; th.textContent=item.label; row.append(th);
        row.insertCell().textContent=item.expected;
        for (const actual of item.actual) {
            const cell=row.insertCell(); cell.dataset.state=actual.state;
            const mark={match:'✓ ', mismatch:'≠ ', unknown:'— '}[actual.state] || '';
            cell.textContent=actual.value === '—' ? '未確認' : mark+actual.value;
        }
    }
    const wrap=document.createElement('div'); wrap.className='fm-parameter-table-wrap';wrap.append(table);container.append(wrap);
    const timing=document.createElement('p');timing.className='fm-parameter-timing';
    timing.textContent=`${view.timing.trials}条件 · ${view.timing.duration_s}秒 / 試行 · FB開始${view.timing.feedback_s}秒 · 保存${view.timing.save_hz} Hz`;
    container.append(timing);
}

function updatePhaseSequencePanelCopy(data) {
    const titleEl = document.getElementById('phase-sequence-title');
    const descEl = document.getElementById('phase-sequence-description');
    if (titleEl) titleEl.textContent = 'パラメータ・実機確認';
    if (descEl) renderSequenceParameterView(descEl, data);
    if (data.ui_confirm_hint) {
        phaseSequenceConfirmHint = data.ui_confirm_hint;
    }
    if (data.sequence_type) {
        phaseSequenceType = data.sequence_type;
    }
}

function formatPhaseSequencePairLabel() {
    return `機体1 / 機体2`;
}

function phaseSequenceStateLabel(status, totalTrials = 6) {
    const labels = {
        idle: '未開始',
        preparing: '準備待機',
        arming: '両機を準備中',
        armed: '開始待ち',
        running: '記録中',
        running_autonomous: '水中自律実行中',
        awaiting_upload: 'アップロード待ち',
        waiting_for_logs: 'ログ一括転送中',
        stopping: '停止中',
        stopped: '停止済み',
        completed: `全${totalTrials}条件完了`,
        error: 'エラー',
        unavailable: 'サーバ起動待ち'
    };
    return labels[status] || status || '未開始';
}

function formatSequenceDuration(seconds) {
    const totalSeconds = Math.max(0, Math.ceil(Number(seconds) || 0));
    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.floor((totalSeconds % 3600) / 60);
    const remainingSeconds = totalSeconds % 60;
    if (hours > 0) {
        return `${hours}:${String(minutes).padStart(2, '0')}:${String(remainingSeconds).padStart(2, '0')}`;
    }
    return `${minutes}:${String(remainingSeconds).padStart(2, '0')}`;
}

async function loadPhaseSequenceStatus() {
    const stateEl = document.getElementById('phase-sequence-state');
    const detailEl = document.getElementById('phase-sequence-detail');
    const startBtn = document.getElementById('btn-start-phase-sequence');
    const stopBtn = document.getElementById('btn-stop-phase-sequence');
    if (!stateEl || !detailEl) return;
    try {
        const res = await fetch('/api/experiment/sequence', { cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const status = data.status || 'idle';
        phaseSequenceLastStatus = status;
        const totalTrials = Number(data.total_trials || 6);
        if (Array.isArray(data.default_agent_ids) && data.default_agent_ids.length === 2) {
            phaseSequenceAgentIds = data.default_agent_ids.map((id) => Number(id));
        }
        if (Number.isFinite(Number(data.phase_reference_agent))) {
            phaseSequenceReferenceId = Number(data.phase_reference_agent);
        }
        if (Number.isFinite(Number(data.phase_partner_agent))) {
            phaseSequencePartnerId = Number(data.phase_partner_agent);
        }
        updatePhaseSequencePanelCopy(data);
        if (Number.isFinite(Number(data.expected_kappa))) {
            phaseSequenceExpectedKappa = Number(data.expected_kappa);
        } else {
            phaseSequenceExpectedKappa = null;
        }
        const stateLabel = phaseSequenceStateLabel(status, totalTrials);
        if (stateEl.textContent !== stateLabel) {
            stateEl.textContent = stateLabel;
        }
        const stateColor = status === 'error' ? '#b00020' : (phaseSequenceBlockStartStates.has(status) ? '#806000' : '#626264');
        if (stateEl.style.color !== stateColor) {
            stateEl.style.color = stateColor;
        }
        const startDisabled = phaseSequenceBlockStartStates.has(status);
        const stopDisabled = !phaseSequenceActiveStates.has(status);
        if (startBtn && startBtn.disabled !== startDisabled) startBtn.disabled = startDisabled;
        if (stopBtn && stopBtn.disabled !== stopDisabled) stopBtn.disabled = stopDisabled;

        let detailText = '';
        if (status === 'error') {
            const acks = Array.isArray(data.go_ack_agents) ? data.go_ack_agents : [];
            const ackText = acks.length
                ? `受信確認済み: ${acks.map((id) => `#${id}✓`).join(' ')}`
                : '受信確認なし';
            detailText =
                `開始前エラー（自律実行は未開始）｜${ackText}｜${data.error || data.message || '原因不明'}`;
        } else if (status === 'awaiting_upload') {
            detailText = `${totalTrials}条件完了。水上で「STOP ALL」を押してログを一括アップロードしてください`;
        } else if (status === 'running_autonomous') {
            const endEpoch = Number(data.robot_motion_end_epoch ?? data.expected_end_epoch);
            if (Number.isFinite(endEpoch)) {
                const nowEpoch = Date.now() / 1000;
                const remaining = Math.max(0, endEpoch - nowEpoch);
                const startEpoch = Number(data.motion_start_epoch ?? data.start_at_epoch);
                const elapsed = Number.isFinite(startEpoch)
                    ? Math.max(0, nowEpoch - startEpoch)
                    : null;
                if (remaining > 0) {
                    detailText =
                        `水中自律実行中｜経過 ${elapsed === null ? '—' : formatSequenceDuration(elapsed)}｜残り ${formatSequenceDuration(remaining)}｜${totalTrials}条件完了で中央停止｜PC通信不要`;
                } else {
                    detailText =
                        `ロボットは${totalTrials}条件完了で停止済み。浮上後に「STOP ALL」でログをアップロードしてください`;
                }
            } else {
                detailText = data.message || '水中自律実行中。PC通信は不要です';
            }
        } else if ((status === 'preparing' || status === 'armed') && data.start_at_epoch) {
            const remaining = Math.max(0, data.start_at_epoch - Date.now() / 1000);
            const timing = data.timing || {};
            const firstDelay = Math.max(0, Number(timing.first_start_delay_ms ?? 20000) / 1000);
            const centeredPause = Math.max(0, Number(timing.inter_trial_pause_ms ?? 10000) / 1000);
            const stage = remaining > centeredPause
                ? `入水・姿勢確認｜中央停止まで ${formatSequenceDuration(remaining - centeredPause)}`
                : `中央停止｜動作開始まで ${formatSequenceDuration(remaining)}`;
            const acks = Array.isArray(data.go_ack_agents) ? data.go_ack_agents : [];
            const ackText = acks.length
                ? `GO確認: ${acks.map((id) => `#${id}✓`).join(' ')}`
                : 'GO確認待ち…';
            const totalPreStart = firstDelay + centeredPause;
            detailText =
                `${stage}｜最初の動作まで ${formatSequenceDuration(remaining)}（全体 ${formatSequenceDuration(totalPreStart)}）｜${ackText}｜両機サーボが一度動けばOK`;
        } else if (status === 'stopped' && data.error) {
            detailText = `停止済み｜${data.error}｜${data.message || ''}`;
        } else if (data.current_trial && phaseSequenceActiveStates.has(status)) {
            const condition = data.condition || '';
            if (phaseSequenceType === 'delta_omega_sweep') {
                detailText = `trial ${data.current_trial}/${totalTrials}｜${condition}｜Δωスイープ｜${data.message || ''}`;
            } else {
                const phase = Number(data.phase_difference_target_rad);
                const phaseText = Number.isFinite(phase) ? `${phase.toFixed(6)} rad` : '—';
                detailText = `trial ${data.current_trial}/${totalTrials}｜${condition}｜Δφ=${phaseText}｜${data.message || ''}`;
            }
        } else {
            detailText = data.kappa_yaml_aligned === false ? 'κの設定不一致' : '';
        }
        if (detailEl.textContent !== detailText) {
            detailEl.textContent = detailText;
        }
        renderSequenceHealth(data);
    } catch (err) {
        stateEl.textContent = '接続待ち';
        stateEl.style.color = '#626264';
        detailEl.textContent = 'シーケンス状態を取得できません';
        if (startBtn) startBtn.disabled = true;
        if (stopBtn) stopBtn.disabled = true;
    }
}

function renderSequenceHealth(data) {
    const alertsEl = document.getElementById('phase-sequence-alerts');
    const voltEl = document.getElementById('phase-sequence-voltage');
    if (alertsEl) {
        const alerts = Array.isArray(data.health_alerts) ? data.health_alerts : [];
        const html = alerts.map((a) => `⚠ ${escapeHtmlText(a.message || '')}`).join('<br>');
        if (alertsEl.innerHTML !== html) alertsEl.innerHTML = html;
        alertsEl.style.display = alerts.length ? 'block' : 'none';
    }
    if (voltEl) {
        const volts = data.voltage && typeof data.voltage === 'object' ? data.voltage : {};
        const fmt = (v) => (Number.isFinite(Number(v)) && v !== null ? `${Number(v).toFixed(2)} V` : '—');
        const text = Object.keys(volts).sort((a, b) => Number(a) - Number(b)).map((id) => {
            const v = volts[id] || {};
            return `ID${id} 開始 ${fmt(v.start_v)}｜最低 ${fmt(v.min_v)}｜閾値 ${fmt(v.threshold_v)}`;
        }).join('　');
        if (voltEl.textContent !== text) voltEl.textContent = text;
    }
}

function escapeHtmlText(text) {
    return String(text).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

async function startPhaseSequence() {
    const pairLabel = formatPhaseSequencePairLabel();
    if (!confirm(`${pairLabel} を中央姿勢にして開始予約を送信します。${phaseSequenceConfirmHint}`)) {
        return;
    }
    const startBtn = document.getElementById('btn-start-phase-sequence');
    if (startBtn) startBtn.disabled = true;
    try {
        const res = await fetch('/api/experiment/sequence/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ agent_ids: phaseSequenceAgentIds })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        await loadPhaseSequenceStatus();
    } catch (err) {
        alert(`自動シーケンスを開始できません: ${err.message}`);
        await loadPhaseSequenceStatus();
    }
}

async function stopPhaseSequence() {
    if (!confirm('自動シーケンスを安全停止します。実行中の条件は中断され、次条件へは進みません。')) {
        return;
    }
    try {
        const res = await fetch('/api/experiment/sequence/stop', { method: 'POST' });
        if (!res.ok) throw new Error(await readApiError(res));
        await loadPhaseSequenceStatus();
    } catch (err) {
        alert(`自動シーケンスを停止できません: ${err.message}`);
    }
}

// --- Telemetry & Charting ---
let telemetryWs = null;
const maxDataPoints = 100;

const chartConfigs = {
    Angle: { id: 'chartAngle', color: '#0017c1', min: 0, max: 180 },
    Flex: { id: 'chartFlex', color: '#006e54', min: 500, max: 900 },
    Light: { id: 'chartLight', color: '#806000', min: 0, max: 4095 },
    Current: { id: 'chartCurrent', color: '#b00020', min: 0, max: 4095 },
    Power: { id: 'chartPower', color: '#8b5cf6', min: 0, max: 50000 },
    Voltage: { id: 'chartVoltage', color: '#ec4899', min: 0, max: 10 }
};

const charts = {};
const chartData = {};

function updateChartScale(key) {
    if (!charts[key]) return;
    const minInput = document.getElementById(`min${key}`);
    const maxInput = document.getElementById(`max${key}`);
    if (minInput && maxInput) {
        const minVal = parseFloat(minInput.value);
        const maxVal = parseFloat(maxInput.value);
        if (!isNaN(minVal) && !isNaN(maxVal) && minVal < maxVal) {
            charts[key].options.scales.y.min = minVal;
            charts[key].options.scales.y.max = maxVal;
            charts[key].update();
            
            // Save to localStorage
            localStorage.setItem(`chartScale_${key}`, JSON.stringify({ min: minVal, max: maxVal }));
        }
    }
}

function initCharts() {
    for (const [key, config] of Object.entries(chartConfigs)) {
        const ctx = document.getElementById(config.id);
        if (!ctx) continue;
        
        // Load from localStorage if exists
        const saved = localStorage.getItem(`chartScale_${key}`);
        if (saved) {
            try {
                const parsed = JSON.parse(saved);
                config.min = parsed.min;
                config.max = parsed.max;
                
                // Update DOM inputs
                const minInput = document.getElementById(`min${key}`);
                const maxInput = document.getElementById(`max${key}`);
                if (minInput) minInput.value = parsed.min;
                if (maxInput) maxInput.value = parsed.max;
            } catch (e) {
                console.error("Failed to parse saved chart scale", e);
            }
        }
        
        chartData[key] = {
            labels: Array(maxDataPoints).fill(''),
            datasets: []
        };
        
        charts[key] = new Chart(ctx, {
            type: 'line',
            data: chartData[key],
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,
                scales: {
                    x: { display: false },
                    y: { 
                        min: config.min, 
                        max: config.max,
                        grid: { color: window.fleetThemeColors?.().grid || '#d9d9db' },
                        ticks: { color: window.fleetThemeColors?.().muted || '#626264' }
                    }
                },
                plugins: {
                    legend: {
                        labels: { color: window.fleetThemeColors?.().text || '#1a1a1c' }
                    }
                }
            }
        });
    }
}

function connectTelemetryWs() {
    const wsUrl = `ws://${window.location.host}/ws/telemetry`;
    telemetryWs = new WebSocket(wsUrl);
    
    telemetryWs.onmessage = (event) => {
        try {
            const data = JSON.parse(event.data);
            if (data.type === 'fm_event' && data.line) {
                appendFleetTerminalLine(data.line, '#c4b5fd');
                return;
            }
            updateCharts(data);
        } catch (e) {
            console.error("Failed to parse telemetry:", e);
        }
    };
    
    telemetryWs.onclose = () => {
        setTimeout(connectTelemetryWs, 2000); // Reconnect
    };
}

function updateCharts(data) {
    const agentId = data.id;
    const label = `Robot ${agentId}`;
    let touchedCharts = false;
    
    // Calculate Power (Voltage * Current)
    let power = 0;
    if (data.current !== undefined && data.volt !== undefined) {
        power = Math.abs(data.current * data.volt); // If current is raw/mA, power is proportional
    }

    // Map telemetry fields to chart keys
    const fieldMapping = {
        Angle: data.angle,
        Flex: data.flex,
        Light: data.light,
        Current: data.current,
        Power: power,
        Voltage: data.volt
    };
    
    for (const [key, value] of Object.entries(fieldMapping)) {
        if (value === undefined || !charts[key]) continue;
        
        let dataset = chartData[key].datasets.find(ds => ds.label === label);
        if (!dataset) {
            // Pick a color based on agent ID
            const hue = (agentId * 137.5) % 360;
            const color = `hsl(${hue}, 70%, 50%)`;
            
            dataset = {
                label: label,
                data: Array(maxDataPoints).fill(null),
                borderColor: color,
                borderWidth: 2,
                pointRadius: 0,
                tension: 0.2
            };
            chartData[key].datasets.push(dataset);
        }
        
        dataset.data.push(value);
        dataset.data.shift();
        touchedCharts = true;
    }
    if (touchedCharts) {
        scheduleChartRedraw();
    }
}

let chartRedrawScheduled = false;

function scheduleChartRedraw() {
    if (chartRedrawScheduled) return;
    chartRedrawScheduled = true;
    requestAnimationFrame(() => {
        chartRedrawScheduled = false;
        for (const key of Object.keys(charts)) {
            if (charts[key]) {
                charts[key].update('none');
            }
        }
    });
}

// Initialize on load
document.addEventListener('DOMContentLoaded', () => {
    initCharts();
    connectTelemetryWs();
});


// --- Records Management ---
async function loadRecords() {
    try {
        const response = await fetch('/api/records');
        const data = await response.json();
        
        const tbody = document.getElementById('records-tbody');
        tbody.innerHTML = '';
        
        if (!data.records || data.records.length === 0) {
            tbody.innerHTML = '<tr><td colspan="3" style="text-align: center; padding: 2rem; color: var(--text-muted);">まだ記録がありません</td></tr>';
            return;
        }
        
        // Sort by robot_id (asc), then by timestamp (asc)
        const sortedRecords = [...data.records].sort((a, b) => {
            const idDiff = parseInt(a.robot_id) - parseInt(b.robot_id);
            if (idDiff !== 0) return idDiff;
            return new Date(a.timestamp) - new Date(b.timestamp);
        });
        
        let lastRobotId = null;
        
        sortedRecords.forEach(record => {
            // Add a visual separator when robot ID changes
            if (lastRobotId !== null && lastRobotId !== record.robot_id) {
                const sep = document.createElement('tr');
                sep.innerHTML = `<td colspan="4" style="border-bottom: 2px solid rgba(255,255,255,0.2);"></td>`;
                tbody.appendChild(sep);
            }
            lastRobotId = record.robot_id;
            
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td style="padding: 0.75rem; border-bottom: 1px solid rgba(255,255,255,0.05); color: #626264;">${record.timestamp}</td>
                <td style="padding: 0.75rem; border-bottom: 1px solid rgba(255,255,255,0.05);"><span class="badge" style="background: rgba(59,130,246,0.2); color: #0017c1; font-size: 1.1rem; padding: 4px 8px;">#${record.robot_id}</span></td>
                <td style="padding: 0.75rem; border-bottom: 1px solid rgba(255,255,255,0.05); font-size: 1.1rem;">${record.memo}</td>
                <td style="padding: 0.75rem; border-bottom: 1px solid rgba(255,255,255,0.05); text-align: right; white-space: nowrap;">
                    <button class="btn" style="background: transparent; border: 1px solid #0017c1; color: #0017c1; padding: 0.3rem 0.6rem; font-size: 0.8rem; margin-right: 0.5rem;" onclick="editRecord('${record.timestamp}', '${record.robot_id}', '${record.memo.replace(/'/g, "\\'")}')">編集</button>
                    <button class="btn" style="background: transparent; border: 1px solid #b00020; color: #b00020; padding: 0.3rem 0.6rem; font-size: 0.8rem;" onclick="deleteRecord('${record.timestamp}', '${record.robot_id}')">削除</button>
                </td>
            `;
            tbody.appendChild(tr);
        });
    } catch (e) {
        console.error("Failed to load records", e);
    }
}

async function submitRecord() {
    const robotId = document.getElementById('record-robot-id').value;
    const memo = document.getElementById('record-memo').value;
    
    if (!robotId || !memo) {
        alert("ロボット番号とメモを入力してください。");
        return;
    }
    
    try {
        const response = await fetch('/api/records', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                robot_id: parseInt(robotId),
                memo: memo
            })
        });
        
        if (response.ok) {
            document.getElementById('record-memo').value = '';
            loadRecords(); // Refresh table
        } else {
            alert("エラーが発生しました。");
        }
    } catch (e) {
        console.error("Failed to submit record", e);
    }
}

// Populate robot ID dropdown (1-20)
function initRecordsDropdown() {
    const select = document.getElementById('record-robot-id');
    if (!select) return;
    
    select.innerHTML = '<option value="">選択...</option>';
    for (let i = 1; i <= 20; i++) {
        const option = document.createElement('option');
        option.value = i;
        option.textContent = i;
        select.appendChild(option);
    }
}

// Load records on init
document.addEventListener('DOMContentLoaded', () => {
    initRecordsDropdown();
    loadRecords();
});

async function editRecord(timestamp, robotId, currentMemo) {
    const newMemo = prompt("新しいメモを入力してください:", currentMemo);
    if (newMemo === null || newMemo === currentMemo) return;
    
    try {
        const response = await fetch('/api/records', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                timestamp: timestamp,
                robot_id: parseInt(robotId),
                new_memo: newMemo
            })
        });
        
        if (response.ok) {
            loadRecords(); // Refresh table
            loadFleet(true); // Refresh fleet ledger
        } else {
            alert("エラーが発生しました。");
        }
    } catch (e) {
        console.error("Failed to edit record", e);
    }
}

async function deleteRecord(timestamp, robotId) {
    if (!confirm(`この記録を削除しますか？\n日時: ${timestamp}\nロボットID: ${robotId}`)) return;
    
    try {
        const response = await fetch('/api/records', {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                timestamp: timestamp,
                robot_id: parseInt(robotId)
            })
        });
        
        if (response.ok) {
            loadRecords(); // Refresh table
            loadFleet(true); // Refresh fleet ledger
        } else {
            alert("エラーが発生しました。");
        }
    } catch (e) {
        console.error("Failed to delete record", e);
    }
}

// Theme changes update chart styling without changing data, scales, or experiments.
document.addEventListener('fleet-theme-change', () => {
    const colors = window.fleetThemeColors?.();
    if (!colors) return;
    for (const chart of Object.values(charts)) {
        chart.options.scales.y.grid.color = colors.grid;
        chart.options.scales.y.ticks.color = colors.muted;
        chart.options.plugins.legend.labels.color = colors.text;
        chart.update('none');
    }
});
