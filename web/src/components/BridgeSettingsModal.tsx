import { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Play,
  RefreshCw,
  ShieldAlert,
  WifiOff,
  X,
} from 'lucide-react';
import type { BridgeDigestStatus, BridgeStatusSummary } from '../types';
import {
  getBridgeDigestStatus,
  loadBridgeSettings,
  saveBridgeSettings,
  testBridgeConnection,
  triggerBridgeDigest,
} from '../services/bridgeClient';

interface BridgeSettingsModalProps {
  open: boolean;
  onClose: () => void;
  bridgeStatus: BridgeStatusSummary;
  onStatusUpdated: (status: BridgeStatusSummary) => void;
  onDigestFinished?: () => void;
}

export function BridgeSettingsModal({
  open,
  onClose,
  bridgeStatus,
  onStatusUpdated,
  onDigestFinished,
}: BridgeSettingsModalProps) {
  const [baseUrl, setBaseUrl] = useState('http://127.0.0.1:8765');
  const [token, setToken] = useState('');
  const [showToken, setShowToken] = useState(false);
  const [testing, setTesting] = useState(false);
  const [localTestResult, setLocalTestResult] = useState<BridgeStatusSummary | null>(null);

  const [triggering, setTriggering] = useState(false);
  const [digestStatus, setDigestStatus] = useState<BridgeDigestStatus | null>(null);
  const [triggerError, setTriggerError] = useState('');

  const pollTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!open) {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
      return;
    }
    const settings = loadBridgeSettings();
    setBaseUrl(settings.baseUrl);
    setToken(settings.token);
    setLocalTestResult(bridgeStatus);
    setTriggerError('');
  }, [open, bridgeStatus]);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
      }
    };
  }, []);

  if (!open) return null;

  const stopPolling = () => {
    if (pollTimerRef.current) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  const startPollingDigestStatus = () => {
    stopPolling();
    pollTimerRef.current = window.setInterval(async () => {
      try {
        const st = await getBridgeDigestStatus();
        setDigestStatus(st);
        if (!st.running) {
          stopPolling();
          setTriggering(false);
          onDigestFinished?.();
        }
      } catch {
        stopPolling();
        setTriggering(false);
      }
    }, 2500);
  };

  const handleSaveAndTest = async () => {
    saveBridgeSettings({ baseUrl, token });
    setTesting(true);
    setTriggerError('');
    try {
      const result = await testBridgeConnection(baseUrl, token);
      setLocalTestResult(result);
      onStatusUpdated(result);
    } finally {
      setTesting(false);
    }
  };

  const handleTriggerDigest = async () => {
    saveBridgeSettings({ baseUrl, token });
    setTriggerError('');
    setTriggering(true);
    try {
      const resp = await triggerBridgeDigest(null, false);
      setDigestStatus(resp);
      if (resp.running) {
        startPollingDigestStatus();
      } else {
        setTriggering(false);
        onDigestFinished?.();
      }
    } catch (err) {
      setTriggering(false);
      setTriggerError(err instanceof Error ? err.message : String(err));
    }
  };

  const shownStatus = localTestResult || bridgeStatus;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="bridge-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card">
        <div className="modal-header">
          <h2 id="bridge-modal-title">本机 Bridge 设置</h2>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            aria-label="关闭设置弹窗"
          >
            <X size={17} />
          </button>
        </div>

        <div className="modal-body">
          <p className="modal-desc">
            纯本地 Prompt 传递：直接调用你本机已登录的官方 CLI（<code>agy</code> 或 <code>gemini</code>，无任何反代）。白名单来源（本站 GitHub Pages 与本机 localhost）已自动免密直连，无需手动填 Token。
          </p>

          <label className="form-field">
            <span>Bridge 地址</span>
            <input
              type="url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="http://127.0.0.1:8765"
            />
          </label>

          <label className="form-field">
            <span>X-Bridge-Token（可选，白名单来源默认免填）</span>
            <div className="password-input-wrap">
              <input
                type={showToken ? 'text' : 'password'}
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="输入启动 Bridge 时生成的访问 Token"
              />
              <button
                type="button"
                className="icon-btn"
                onClick={() => setShowToken((v) => !v)}
                aria-label={showToken ? '隐藏 Token' : '显示 Token'}
              >
                {showToken ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
          </label>

          <div className="modal-actions-row">
            <button
              type="button"
              className="btn-primary"
              onClick={handleSaveAndTest}
              disabled={testing}
            >
              {testing ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <RefreshCw size={14} />
              )}
              保存并测试连通性与 Token
            </button>
          </div>

          <div
            className={`status-diagnostic status-diagnostic--${shownStatus.state}`}
          >
            <div className="status-diagnostic-head">
              {shownStatus.state === 'ready' ? (
                <CheckCircle2 size={16} />
              ) : shownStatus.state === 'unauthorized' ? (
                <ShieldAlert size={16} />
              ) : (
                <WifiOff size={16} />
              )}
              <strong>
                {shownStatus.state === 'ready'
                  ? '已就绪'
                  : shownStatus.state === 'unauthorized'
                    ? '401 Token 错误'
                    : '离线'}
              </strong>
            </div>
            <p>{shownStatus.message}</p>
            {shownStatus.health && (
              <div className="status-diagnostic-meta">
                <span>服务：{shownStatus.health.service || 'bridge'}</span>
                <span>
                  CLI：{shownStatus.health.cli_available ? '可用' : '不可用'}
                  {shownStatus.health.cli_executable
                    ? ` (${shownStatus.health.cli_executable})`
                    : ''}
                </span>
                <span>
                  鉴权：{shownStatus.health.auth_required ? '已开启' : '未开启'}
                </span>
              </div>
            )}
          </div>

          <hr className="modal-divider" />

          <div className="digest-trigger-box">
            <div className="digest-trigger-info">
              <h3>手动触发今日调研</h3>
              <p>
                调用 <code>POST /api/trigger-digest</code> 在本机抓取并生成最新日报，随后自动轮询执行状态。
              </p>
            </div>
            <button
              type="button"
              className="btn-secondary"
              onClick={handleTriggerDigest}
              disabled={triggering || shownStatus.state !== 'ready'}
            >
              {triggering ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <Play size={14} />
              )}
              {triggering ? '调研运行中…' : '手动触发今日调研'}
            </button>

            {triggerError && <div className="chat-error-box">{triggerError}</div>}

            {digestStatus && (
              <div className="digest-status-log">
                <div>
                  状态：<strong>{digestStatus.running ? '运行中' : digestStatus.status || '已完成'}</strong>
                  {digestStatus.last_exit_code !== undefined &&
                    digestStatus.last_exit_code !== null && (
                      <span> · 退出码：{digestStatus.last_exit_code}</span>
                    )}
                </div>
                {digestStatus.message && <div>{digestStatus.message}</div>}
                {digestStatus.last_error && (
                  <div className="error-text">{digestStatus.last_error}</div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
