import type { Metadata } from "next";

const about = "Open your own files, edit them, and ask Orvima for a change. It shows you the change before anything happens.";

export const metadata: Metadata = {
  metadataBase: new URL("https://orvima.in"),
  title: "Orvima IDE",
  description: about,
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg", apple: "/icon-192.png" },
  alternates: { canonical: "/ide/" },
  openGraph: { title: "Orvima IDE", description: about, url: "https://orvima.in/ide/", images: ["/og.png"] },
};

export default function IdeLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
