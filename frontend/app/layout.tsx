import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "MarketTwin",
  description: "Find the cheapest evidence that could change your launch decision.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
