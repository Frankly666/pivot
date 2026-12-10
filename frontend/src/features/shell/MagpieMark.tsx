/**
 * SA-84 · 设置页 Magpie 入口图标。
 * 直接复用 LobeHub 官方 Magpie Mono 组件，不自绘、不另做一套界面。
 * 来源: https://icons.lobehub.com/
 * 原始文件: frontend/node_modules/@lobehub/icons/es/Magpie/components/Mono.mjs
 * 6.21.0 的 exports 声明了 es/<name>/Mono -> es/<name>/Mono.mjs，但包里没有这个文件；
 * components 目录下的 Mono 又不在 exports 里，所以走相对路径直接引用包内文件
 * （与 scripts/generateLobeIcons.mjs 改写 ../style.mjs 的做法一致）。
 */
import MagpieMono from '../../../node_modules/@lobehub/icons/es/Magpie/components/Mono.mjs';

export interface MagpieMarkProps {
  size?: number;
  className?: string;
}

export function MagpieMark({ size = 16, className }: MagpieMarkProps) {
  return <MagpieMono size={size} className={className} />;
}

export default MagpieMark;
