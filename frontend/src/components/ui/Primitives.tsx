import React, { useEffect, useRef } from "react";
import { clsx } from "clsx";

export function Card({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={clsx(
        "rounded-lg border border-[#243040] bg-[#131a22] p-4 shadow-sm",
        className
      )}
    >
      {children}
    </div>
  );
}

export function Button({
  variant = "primary",
  size = "md",
  className,
  type = "button",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  size?: "sm" | "md";
}) {
  const base =
    "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#76b900] disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer";
  const sizes = {
    sm: "px-2.5 py-1.5 text-xs",
    md: "px-3.5 py-2 text-sm",
  };
  const variants = {
    primary: "bg-[#76b900] text-[#0b0f14] hover:bg-[#89d400]",
    secondary: "bg-[#19222d] text-[#e6edf3] border border-[#2d3b4e] hover:bg-[#222e3d]",
    danger: "bg-[#ef4444]/15 text-[#fca5a5] border border-[#ef4444]/40 hover:bg-[#ef4444]/25",
    ghost: "bg-transparent text-[#93a1b3] hover:text-[#e6edf3] hover:bg-[#19222d]",
  };
  return (
    <button
      type={type}
      className={clsx(base, sizes[size], variants[variant], className)}
      {...props}
    />
  );
}

export function Badge({
  tone = "neutral",
  children,
}: {
  tone?: "green" | "amber" | "red" | "blue" | "neutral";
  children: React.ReactNode;
}) {
  const tones = {
    green: "bg-[#76b900]/15 text-[#9ee81f] border-[#76b900]/40",
    amber: "bg-[#f59e0b]/15 text-[#fcd34d] border-[#f59e0b]/40",
    red: "bg-[#ef4444]/15 text-[#fca5a5] border-[#ef4444]/40",
    blue: "bg-[#38bdf8]/15 text-[#7dd3fc] border-[#38bdf8]/40",
    neutral: "bg-[#19222d] text-[#cbd5e1] border-[#2d3b4e]",
  };
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium",
        tones[tone]
      )}
    >
      {children}
    </span>
  );
}

export function NativeDialog({
  open,
  title,
  size = "md",
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  size?: "md" | "xl";
  onClose: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = React.useId();

  useEffect(() => {
    const dlg = ref.current;
    if (!dlg) return;
    if (open && !dlg.open) {
      dlg.showModal();
    } else if (!open && dlg.open) {
      dlg.close();
    }
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        onClose();
      }}
      className={clsx("w-full", size === "xl" && "ds-dialog-xl")}
    >
      <div className="flex items-center justify-between border-b border-[#243040] px-5 py-3.5">
        <h1 id={titleId} className="text-base font-semibold text-[#e6edf3]">
          {title}
        </h1>
        <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close dialog">
          ✕
        </Button>
      </div>
      <div className="p-5">{children}</div>
    </dialog>
  );
}
