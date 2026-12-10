/**
 * SA-84 · 设置页 Magpie 入口图标。
 * 直接复用 LobeHub 官方 Magpie Mono 组件，不自绘、不另做一套界面。
 * 来源: https://icons.lobehub.com/
 * 原始文件: frontend/node_modules/@lobehub/icons/es/Magpie/components/Mono.mjs
 */
import MagpieMono from '@lobehub/icons/es/Magpie/components/Mono.mjs';

export interface MagpieMarkProps {
  size?: number;
  className?: string;
}

export function MagpieMark({ size = 16, className }: MagpieMarkProps) {
  return <MagpieMono size={size} className={className} />;
}

export default MagpieMark;
