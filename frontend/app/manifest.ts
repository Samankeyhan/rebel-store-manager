import type { MetadataRoute } from "next"
import icon192 from "@/branding/icon-192.png"
import icon512 from "@/branding/icon-512.png"
import maskable from "@/branding/icon-maskable-512.png"
import { APP_DESCRIPTION, APP_NAME, APP_NAME_SHORT, BACKGROUND_COLOR, THEME_COLOR } from "@/lib/brand"

export const dynamic = "force-static"

/** «افزودن به صفحه اصلی» on a phone: the name, the icon and the colours come from branding/. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: APP_NAME,
    short_name: APP_NAME_SHORT,
    description: APP_DESCRIPTION,
    lang: "fa",
    dir: "rtl",
    start_url: "/",
    display: "standalone",
    background_color: BACKGROUND_COLOR,
    theme_color: THEME_COLOR,
    icons: [
      { src: icon192.src, sizes: "192x192", type: "image/png" },
      { src: icon512.src, sizes: "512x512", type: "image/png" },
      { src: maskable.src, sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  }
}
