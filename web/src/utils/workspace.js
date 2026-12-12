/** 会话工作区辅助：后端在目录被外部删除时会自动重建，这里负责把这件事告知用户。 */
export function workspaceRecreated(session) {
  if (!session) return false
  try {
    const meta = typeof session.meta === 'string' ? JSON.parse(session.meta || '{}') : session.meta
    return !!(meta && meta.workspace_recreated)
  } catch {
    return false
  }
}

export function workspaceRecreatedToast(session, toast, t) {
  if (!workspaceRecreated(session)) return
  const msg = t
    ? t('chat.workspaceRecreated', {}, '原工作区已不存在，已自动重建为空目录，请把文件放回该目录或另选工作区')
    : '原工作区已不存在，已自动重建为空目录，请把文件放回该目录或另选工作区'
  toast(msg, 'warn', 7000)
}
