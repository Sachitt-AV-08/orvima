import type { Metadata } from "next";
import { Inter, JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-jakarta",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-jetbrains",
  display: "swap",
});

export const metadata: Metadata = {
  metadataBase: new URL("https://orvima.in"),
  title: "Orvima — Your AI for Chrome, Desktop & Android",
  description:
    "An AI assistant that uses your browser, computer, and Android phone—pausing to ask you before clicking Buy, Send, or Delete.",
  manifest: "/manifest.webmanifest",
  icons: {
    icon: "/icon.svg",
    apple: "/icon.svg",
  },
  openGraph: {
    title: "Orvima — Your AI for Chrome, Desktop & Android",
    description:
      "Automate tasks across Chrome, Desktop, and Android privately—with built-in approval holds before any important action.",
    url: "https://orvima.in",
    images: ["/og.png"],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${inter.variable} ${jakarta.variable} ${jetbrainsMono.variable} dark scroll-smooth`}>
      <body className="bg-[#07090d] font-sans text-[#eef2f7] antialiased">
        {children}
      </body>
    </html>
  );
}
