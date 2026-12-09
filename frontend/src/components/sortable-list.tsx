import { useEffect, useRef, type CSSProperties, type ReactNode } from 'react'
import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
  type Modifier,
} from '@dnd-kit/core'
import {
  horizontalListSortingStrategy,
  rectSortingStrategy,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'

import { cn } from '@/lib/utils'

type Axis = 'vertical' | 'horizontal' | 'wrap'

const STRATEGY = {
  vertical: verticalListSortingStrategy,
  horizontal: horizontalListSortingStrategy,
  wrap: rectSortingStrategy,
}
const onlyVertical: Modifier = ({ transform }) => ({ ...transform, x: 0 })

/**
 * A list someone puts in their own order by dragging its items, where each
 * item is also a link or a button. A mouse drag starts after a few pixels of
 * travel, so a click stays a click; a finger holds the item a moment first,
 * so the list still scrolls. From the keyboard, Space picks the focused item
 * up, the arrows move it and Space drops it (Enter still opens it).
 * A click that ends a drag is swallowed, so dropping a link doesn't follow it.
 */
export function SortableList({
  ids,
  axis,
  disabled,
  onMove,
  children,
}: {
  ids: string[]
  axis: Axis
  disabled?: boolean
  onMove: (from: string, to: string) => void
  children: ReactNode
}) {
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 300, tolerance: 8 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
      keyboardCodes: { start: ['Space'], cancel: ['Escape'], end: ['Space', 'Enter'] },
    }),
  )
  const handleDragEnd = ({ active, over }: DragEndEvent) => {
    if (over && active.id !== over.id) onMove(String(active.id), String(over.id))
  }
  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      modifiers={axis === 'vertical' ? [onlyVertical] : undefined}
      onDragEnd={handleDragEnd}
    >
      <SortableContext items={ids} strategy={STRATEGY[axis]} disabled={disabled}>
        {children}
      </SortableContext>
    </DndContext>
  )
}

/** One item of a `SortableList`. Its child keeps its own role and focus. */
export function SortableItem({ id, className, children }: { id: string; className?: string; children: ReactNode }) {
  const { setNodeRef, listeners, attributes, transform, transition, isDragging } = useSortable({ id })
  // Set while a drag is on, cleared just after it ends, so the
  // click a mouse release sends right after a drop is dropped with it.
  const dragged = useRef(false)
  useEffect(() => {
    if (isDragging) {
      dragged.current = true
      return
    }
    const timer = setTimeout(() => (dragged.current = false))
    return () => clearTimeout(timer)
  }, [isDragging])
  const style: CSSProperties = {
    transform: CSS.Translate.toString(transform),
    transition,
  }
  // The wrapper isn't a control of its own: the link or button inside is.
  const described = { ...attributes, role: undefined, tabIndex: undefined }
  return (
    <div
      ref={setNodeRef}
      style={style}
      {...described}
      {...listeners}
      onClickCapture={(event) => {
        if (dragged.current) {
          event.preventDefault()
          event.stopPropagation()
        }
      }}
      // Links and images are natively draggable; that drag would end this one.
      onDragStart={(event) => event.preventDefault()}
      className={cn(className, isDragging && 'relative z-10 opacity-80')}
    >
      {children}
    </div>
  )
}
