"use client";

import * as React from "react";

export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  children?: React.ReactNode;
}

export interface CardHeaderProps extends React.HTMLAttributes<HTMLDivElement> {
  children?: React.ReactNode;
}

export interface CardTitleProps extends React.HTMLAttributes<HTMLHeadingElement> {
  children?: React.ReactNode;
}

export interface CardDescriptionProps
  extends React.HTMLAttributes<HTMLParagraphElement> {
  children?: React.ReactNode;
}

export interface CardContentProps extends React.HTMLAttributes<HTMLDivElement> {
  children?: React.ReactNode;
}

export interface CardFooterProps extends React.HTMLAttributes<HTMLDivElement> {
  children?: React.ReactNode;
}

export function Card({ className, children, ...props }: CardProps) {
  return (
    <div
      className={["card", className].filter(Boolean).join(" ").trim()}
      {...props}
    >
      {children}
    </div>
  );
}

Card.displayName = "Card";

export function CardHeader({
  className,
  children,
  ...props
}: CardHeaderProps) {
  return (
    <div
      className={["flex flex-col space-y-1.5 p-6", className]
        .filter(Boolean)
        .join(" ")
        .trim()}
      {...props}
    >
      {children}
    </div>
  );
}

CardHeader.displayName = "CardHeader";

export function CardTitle({
  className,
  children,
  ...props
}: CardTitleProps) {
  return (
    <h3
      className={["text-xl font-semibold tracking-tight", className]
        .filter(Boolean)
        .join(" ")
        .trim()}
      {...props}
    >
      {children}
    </h3>
  );
}

CardTitle.displayName = "CardTitle";

export function CardDescription({
  className,
  children,
  ...props
}: CardDescriptionProps) {
  return (
    <p
      className={["text-sm text-muted-foreground", className]
        .filter(Boolean)
        .join(" ")
        .trim()}
      {...props}
    >
      {children}
    </p>
  );
}

CardDescription.displayName = "CardDescription";

export function CardContent({
  className,
  children,
  ...props
}: CardContentProps) {
  return (
    <div
      className={["p-6 pt-0", className].filter(Boolean).join(" ").trim()}
      {...props}
    >
      {children}
    </div>
  );
}

CardContent.displayName = "CardContent";

export function CardFooter({
  className,
  children,
  ...props
}: CardFooterProps) {
  return (
    <div
      className={["flex items-center pt-6", className]
        .filter(Boolean)
        .join(" ")
        .trim()}
      {...props}
    >
      {children}
    </div>
  );
}

CardFooter.displayName = "CardFooter";
