"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Ellipsis } from "lucide-react";

/**
 * 按钮旁确认弹层（DESIGN §5.7 Popover）：破坏性操作（删除/清除缓存/取消）
 * 在触发按钮旁弹出小气泡二次确认，替代 window.confirm。
 * 点击气泡外区域或按 Esc 关闭；确认时先关气泡再执行回调。
 */
export function ConfirmPopover({
  message,
  confirmLabel = "确定",
  cancelLabel = "取消",
  danger = true,
  disabled = false,
  busy = false,
  triggerClassName = "btn btn-ghost btn-sm",
  triggerLabel,
  trigger,
  onConfirm,
}: {
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** 危险确认按钮用绯红文字（安静地危险，§5.1 Danger-ghost） */
  danger?: boolean;
  disabled?: boolean;
  busy?: boolean;
  triggerClassName?: string;
  triggerLabel: string;
  trigger?: ReactNode;
  onConfirm: () => void | Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <span
      ref={wrapRef}
      className="pop-wrap"
      onClick={(e) => e.stopPropagation()}
    >
      <button
        type="button"
        className={triggerClassName}
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {trigger ?? triggerLabel}
      </button>
      {open && (
        <span className="popover" role="dialog" aria-label={message}>
          <span className="popover-text" style={{ display: "block" }}>
            {message}
          </span>
          <span className="popover-actions">
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>
              {cancelLabel}
            </button>
            <button
              type="button"
              className={danger ? "btn btn-danger-ghost btn-sm" : "btn btn-secondary btn-sm"}
              disabled={busy}
              onClick={() => {
                setOpen(false);
                void onConfirm();
              }}
            >
              {busy && <span className="btn-spinner" aria-hidden="true" />}
              {confirmLabel}
            </button>
          </span>
        </span>
      )}
    </span>
  );
}

/**
 * 无触发器的确认气泡：给「菜单项点击后在原地二次确认」场景用（§6.2 ⋯ 菜单里的取消/清除）。
 * 需渲染在 .pop-wrap 相对定位容器内。
 */
export function ConfirmBubble({
  message,
  confirmLabel = "确定",
  cancelLabel = "取消",
  danger = true,
  busy = false,
  onConfirm,
  onClose,
}: {
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void | Promise<void>;
  onClose: () => void;
}) {
  return (
    <span className="popover" role="dialog" aria-label={message}>
      <span className="popover-text" style={{ display: "block" }}>
        {message}
      </span>
      <span className="popover-actions">
        <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
          {cancelLabel}
        </button>
        <button
          type="button"
          className={danger ? "btn btn-danger-ghost btn-sm" : "btn btn-secondary btn-sm"}
          disabled={busy}
          onClick={() => {
            onClose();
            void onConfirm();
          }}
        >
          {busy && <span className="btn-spinner" aria-hidden="true" />}
          {confirmLabel}
        </button>
      </span>
    </span>
  );
}

export interface MenuItem {
  label: string;
  icon?: ReactNode;
  danger?: boolean;
  disabled?: boolean;
  onClick: () => void;
}

/** ⋯ 下拉菜单（DESIGN §6.2 操作区收纳）：收纳低频/危险操作。 */
export function DropdownMenu({
  items,
  ariaLabel = "更多操作",
  disabled = false,
}: {
  items: MenuItem[];
  ariaLabel?: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <span
      ref={wrapRef}
      className="pop-wrap"
      onClick={(e) => e.stopPropagation()}
    >
      <button
        type="button"
        className="btn btn-ghost btn-icon"
        disabled={disabled}
        aria-label={ariaLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <Ellipsis size={16} strokeWidth={1.5} />
      </button>
      {open && (
        <span className="menu" role="menu" aria-label={ariaLabel}>
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              className={`menu-item${item.danger ? " danger" : ""}`}
              disabled={item.disabled}
              onClick={() => {
                setOpen(false);
                item.onClick();
              }}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </span>
      )}
    </span>
  );
}
