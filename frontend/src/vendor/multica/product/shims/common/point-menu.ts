// @ts-nocheck
export function shouldOpenRowMenu(){ return false }
export function useRowMenu(){
  return {
    openAtPointer(){}, onOpenChange: () => undefined, anchor: undefined,
    menu: { open: false, point: null }, props: {} as any,
  }
}
