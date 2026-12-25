import brand from "@/branding/brand.json"

/** The app's and the shop's names (branding/brand.json, the one place they are written; tests/test_branding.py). */
export const APP_NAME = brand.appName
export const APP_NAME_SHORT = brand.appNameShort
export const APP_DESCRIPTION = `${brand.appDescription} ${brand.appName}`
export const SHOP_NAME = brand.shopName
export const THEME_COLOR = brand.themeColor
export const BACKGROUND_COLOR = brand.backgroundColor
