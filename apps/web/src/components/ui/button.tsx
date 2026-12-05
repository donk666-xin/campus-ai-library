import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-700 disabled:pointer-events-none disabled:opacity-50 cursor-pointer",
  { variants: {
    variant: { default: "bg-primary text-primary-foreground hover:bg-emerald-950", outline: "border border-border bg-white hover:bg-muted", ghost: "hover:bg-muted text-muted-foreground", destructive: "bg-red-50 text-red-700 hover:bg-red-100" },
    size: { default: "h-10 px-4 py-2", sm: "h-8 px-3 text-xs" },
  }, defaultVariants: { variant: "default", size: "default" } },
);
function Button({ className, variant, size, asChild = false, ...props }:
  React.ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return <Comp className={cn(buttonVariants({ variant, size, className }))} {...props} />;
}
export { Button, buttonVariants };
