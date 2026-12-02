import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wide transition-colors",
  {
    variants: {
      variant: {
        default: "border-sky-400/40 bg-sky-400/15 text-sky-300",
        secondary: "border-[var(--rule)] bg-[var(--deck-2)] text-[var(--muted)]",
        success: "border-emerald-400/40 bg-emerald-400/15 text-emerald-300",
        warning: "border-amber-400/40 bg-amber-400/15 text-amber-300",
        destructive: "border-red-400/40 bg-red-400/15 text-red-300",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
