import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "BidPilot AI",
  description: "Tender intelligence and company workspace",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
