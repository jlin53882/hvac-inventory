// 庫存管理系統 - 行事曆 Google 同步狀態標籤與重試判斷

export function calSyncStatusLabel(status) {
  return status === 'synced' ? '已同步至你的 Google 日曆'
    : status === 'partial_failed' ? '部分同步失敗'
    : status === 'partial_retrying' ? '部分同步重試中'
    : status === 'retrying' ? '同步重試中'
    : status === 'pending' ? '等待同步'
    : status === 'failed' ? '同步失敗'
    : status === 'not_assigned' ? ''
    : status === 'not_bound' ? '未綁定同步 Key'
    : status === 'paused' ? '同步 Key 已停用'
    : status === 'not_targeted' ? '尚未同步至你的日曆'
    : '未綁定同步 Key';
}

export function calSyncStatusIcon(status) {
  return status === 'synced' ? '✅'
    : status === 'partial_failed' ? '⚠️'
    : status === 'partial_retrying' ? '🔄'
    : status === 'retrying' ? '🔄'
    : status === 'pending' ? '⏳'
    : status === 'failed' ? '❌'
    : status === 'paused' ? '⏸️' : '';
}

export function calPersonalSync(e) {
  return e.my_sync_status || {
    status: e.sync_status || 'none',
    key_name: e.sync_error_key || '',
    cal_id: e.sync_error_cal || '',
    error: e.sync_error || '',
    attempts: e.sync_error_attempts || 0,
  };
}

export function calCanRetryPersonal(personal) {
  return Boolean(personal && personal.can_retry === true);
}

export function calCanRetryTeamPerson(person) {
  return Boolean(person && person.can_retry === true);
}

function calHasTeamSyncInfo(team) {
  if (!team) return false;
  return (team.eligible_people || 0)
    + (team.unbound_people || 0)
    + (team.paused_people || 0)
    + (team.inactive_people || 0)
    + (team.fallback_target_count || 0) > 0;
}

export function calTeamHasRetryableTarget(team) {
  return Boolean(team && team.can_retry_all === true);
}

/**
 * 沒有負責人的派工（同步到全部有效 Google 行事曆）的卡片標籤：直接說結果，不只說「同步到哪裡」。
 * 後端沒給逐 Key 計數（舊版 API）時，退回原本的「同步至全部有效 Google 行事曆（N 個）」。
 * @param {object} team 派工的 team_sync。
 * @returns {string}
 */
export function calFallbackSyncLabel(team) {
  const total = team.fallback_target_count || 0;
  const synced = team.fallback_synced_count;
  if (synced === undefined) {
    return `同步至全部有效 Google 行事曆（${total} 個）${team.can_retry_all ? ' ⏳' : ''}`;
  }
  const failed = team.fallback_failed_count || 0;
  const pending = team.fallback_pending_count || 0;
  if (failed) return `❌ ${synced}/${total} 已同步，${failed} 個失敗`;
  if (pending) return `⏳ 同步中（${synced}/${total}）`;
  return `✅ 已同步至 ${total} 個 Google 行事曆`;
}

/**
 * 卡片全員同步標籤的色調：僅「無負責人（fallback）」且後端有逐 Key 計數時依結果變色；
 * 其餘維持原本樣式（unknown）。
 * @param {object} team 派工的 team_sync。
 * @returns {'synced'|'pending'|'failed'|'unknown'}
 */
export function calTeamSyncTone(team) {
  if (!team || !team.fallback_target_count || team.eligible_people || team.fallback_synced_count === undefined) return 'unknown';
  if (team.fallback_failed_count) return 'failed';
  if (team.fallback_pending_count) return 'pending';
  return 'synced';
}

export function calTeamSyncLabel(team) {
  if (!team) return '';
  if (team.fallback_target_count && !team.eligible_people) {
    return calFallbackSyncLabel(team);
  }
  if (!team.eligible_people && !team.fallback_target_count) {
    return '目前沒有可用的 Google 行事曆，請先新增或啟用 Calendar Key';
  }
  if (!calHasTeamSyncInfo(team)) return '';
  const icon = team.failed_people ? ' ⚠️' : team.pending_people || team.retrying_people ? ' ⏳' : '';
  return `團隊：${team.synced_people}/${team.eligible_people} 同步${icon}`;
}
