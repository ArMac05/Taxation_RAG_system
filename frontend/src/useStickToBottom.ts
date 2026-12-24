import { useEffect, useLayoutEffect, useRef } from 'react'

const CLOSE_ENOUGH = 8 // pixels; browsers can stop a fraction short of the end

// Keeps a scrolling box at its end while anything in it grows, such as an answer or the
// message box, or the box itself shrinks. Scrolling up lets go, so reading isn't
// interrupted while an answer streams; scrolling back to the end holds on again.
//   view:   changes when something different is shown, such as another chat
//   active: false shows the top instead, as on the start screen
export function useStickToBottom(view: unknown, active: boolean) {
  const boxRef = useRef<HTMLDivElement>(null)
  const stuck = useRef(true)
  const lastTop = useRef(0)

  useEffect(() => {
    const box = boxRef.current
    if (!box) return
    function handleScroll() {
      if (!box) return
      const toEnd = box.scrollHeight - box.clientHeight - box.scrollTop
      if (toEnd <= CLOSE_ENOUGH) stuck.current = true
      else if (box.scrollTop < lastTop.current) stuck.current = false
      lastTop.current = box.scrollTop
    }
    box.addEventListener('scroll', handleScroll, { passive: true })
    return () => box.removeEventListener('scroll', handleScroll)
  }, [])

  useLayoutEffect(() => {
    const box = boxRef.current
    if (!box) return
    if (!active) {
      box.scrollTop = 0
      return
    }
    function follow() {
      if (!box || !stuck.current) return
      box.scrollTop = box.scrollHeight
      lastTop.current = box.scrollTop // the scroll event for this arrives later
    }
    follow()
    const observer = new ResizeObserver(follow)
    observer.observe(box)
    for (const child of box.children) observer.observe(child)
    return () => observer.disconnect()
  }, [view, active])

  // Call when the person opens a chat or sends a question: they want to see the end
  function stick() {
    stuck.current = true
  }

  return { boxRef, stick }
}
