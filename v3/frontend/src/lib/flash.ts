export const FLASH_COOKIE = "sf_flash";

/** Reads and clears the one-time message a server redirect left for this page. */
export function takeFlash(): string | null {
  const value = document.cookie.match(new RegExp(`(?:^|; )${FLASH_COOKIE}=([^;]*)`))?.[1];
  if (!value) return null;
  document.cookie = `${FLASH_COOKIE}=; path=/; max-age=0`;
  return decodeURIComponent(value);
}
