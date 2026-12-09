export function useActorName() {
  return (type: string, id: string) => `${type}:${id}`
}
