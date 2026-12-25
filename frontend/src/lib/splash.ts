// Экраны запуска для айфона: iOS берёт их только из apple-touch-startup-image, manifest не учитывает.
// Без них iOS может показать при запуске снимок последнего экрана, а на нём бывают медицинские данные.
// Картинки делает branding/make-pwa-images.sh: [ширина, высота в pt, плотность].
const IPHONE_SCREENS: [number, number, number][] = [
  [320, 568, 2],
  [375, 667, 2],
  [414, 736, 3],
  [375, 812, 3],
  [414, 896, 2],
  [414, 896, 3],
  [390, 844, 3],
  [393, 852, 3],
  [402, 874, 3],
  [420, 912, 3],
  [428, 926, 3],
  [430, 932, 3],
  [440, 956, 3],
];

export const STARTUP_IMAGES = IPHONE_SCREENS.map(([w, h, r]) => ({
  url: `/splash/${w * r}x${h * r}.png`,
  media: `(device-width: ${w}px) and (device-height: ${h}px) and (-webkit-device-pixel-ratio: ${r}) and (orientation: portrait)`,
}));
