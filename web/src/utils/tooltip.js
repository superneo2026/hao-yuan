let tipEl = null
let hideTimer = 0

function ensureTip() {
  if (tipEl) return tipEl
  tipEl = document.createElement('div')
  tipEl.className = 'hy-tip'
  tipEl.setAttribute('role', 'tooltip')
  document.body.appendChild(tipEl)
  return tipEl
}

function placeTip(x, y) {
  if (!tipEl) return
  const pad = 10
  const rect = tipEl.getBoundingClientRect()
  let left = x - rect.width / 2
  left = Math.max(pad, Math.min(left, window.innerWidth - rect.width - pad))
  let top = y - rect.height - 10
  if (top < pad) top = y + 16
  tipEl.style.left = `${left}px`
  tipEl.style.top = `${top}px`
}

function showTip(text, x, y) {
  if (!text) return
  clearTimeout(hideTimer)
  const el = ensureTip()
  el.textContent = text
  el.classList.add('show')
  // Position after the text is in the DOM so the measured size is correct.
  requestAnimationFrame(() => placeTip(x, y))
}

function hideTip() {
  if (!tipEl) return
  tipEl.classList.remove('show')
}

function centerOf(el) {
  const rect = el.getBoundingClientRect()
  return { x: rect.left + rect.width / 2, y: rect.top }
}

export const tipDirective = {
  mounted(el, binding) {
    el.__tipText = binding.value || ''
    el.__tipTimer = 0
    const isTouch = window.matchMedia('(hover: none)').matches

    el.__tipShow = (x, y) => showTip(el.__tipText, x, y)
    el.__tipHide = () => hideTip()
    el.__tipCenter = () => {
      const pos = centerOf(el)
      return pos
    }
    el.__tipMouseEnter = () => {
      const pos = centerOf(el)
      showTip(el.__tipText, pos.x, pos.y)
    }
    el.__tipMouseMove = (event) => {
      if (tipEl && tipEl.classList.contains('show')) placeTip(event.clientX, event.clientY)
    }
    el.__tipFocus = () => {
      const pos = centerOf(el)
      showTip(el.__tipText, pos.x, pos.y)
    }

    if (!isTouch) {
      el.addEventListener('mouseenter', el.__tipMouseEnter)
      el.addEventListener('mousemove', el.__tipMouseMove)
      el.addEventListener('mouseleave', el.__tipHide)
      el.addEventListener('focus', el.__tipFocus)
      el.addEventListener('blur', el.__tipHide)
    }

    const clearLongPress = () => {
      if (el.__tipTimer) {
        clearTimeout(el.__tipTimer)
        el.__tipTimer = 0
      }
    }
    el.__tipTouchStart = (event) => {
      if (event.touches.length !== 1) return
      const touch = event.touches[0]
      el.__tipStart = { x: touch.clientX, y: touch.clientY }
      clearLongPress()
      el.__tipTimer = setTimeout(() => {
        el.__tipTimer = 0
        el.__tipSuppressClick = true
        showTip(el.__tipText, touch.clientX, touch.clientY)
      }, 420)
    }
    el.__tipTouchMove = (event) => {
      if (!el.__tipTimer || event.touches.length !== 1) return
      const touch = event.touches[0]
      const dx = Math.abs(touch.clientX - el.__tipStart.x)
      const dy = Math.abs(touch.clientY - el.__tipStart.y)
      if (dx > 8 || dy > 8) clearLongPress()
    }
    el.__tipTouchEnd = () => {
      clearLongPress()
      if (el.__tipSuppressClick) {
        // Keep the flag until the click generated after touchend is swallowed,
        // otherwise a long press would also trigger the button action.
        setTimeout(() => {
          el.__tipSuppressClick = false
        }, 400)
        hideTimer = setTimeout(hideTip, 1500)
      } else {
        hideTip()
      }
    }
    el.__tipClickCapture = (event) => {
      if (!el.__tipSuppressClick) return
      event.preventDefault()
      event.stopPropagation()
      el.__tipSuppressClick = false
    }

    el.addEventListener('touchstart', el.__tipTouchStart, { passive: true })
    el.addEventListener('touchmove', el.__tipTouchMove, { passive: true })
    el.addEventListener('touchend', el.__tipTouchEnd)
    el.addEventListener('touchcancel', el.__tipTouchEnd)
    el.addEventListener('click', el.__tipClickCapture, true)
  },
  updated(el, binding) {
    el.__tipText = binding.value || ''
  },
  unmounted(el) {
    clearTimeout(el.__tipTimer)
    clearTimeout(hideTimer)
    if (el.__tipMouseEnter) {
      el.removeEventListener('mouseenter', el.__tipMouseEnter)
      el.removeEventListener('mousemove', el.__tipMouseMove)
      el.removeEventListener('mouseleave', el.__tipHide)
      el.removeEventListener('focus', el.__tipFocus)
      el.removeEventListener('blur', el.__tipHide)
    }
    if (el.__tipTouchStart) {
      el.removeEventListener('touchstart', el.__tipTouchStart)
      el.removeEventListener('touchmove', el.__tipTouchMove)
      el.removeEventListener('touchend', el.__tipTouchEnd)
      el.removeEventListener('touchcancel', el.__tipTouchEnd)
    }
    if (el.__tipClickCapture) el.removeEventListener('click', el.__tipClickCapture, true)
    hideTip()
  }
}
