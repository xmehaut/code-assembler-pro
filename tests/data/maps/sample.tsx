import React from "react";
type Kept1 = { name: string };
export const Kept2: React.FC<Kept1> = ({ name }) => <p>{hidden(name)}</p>;
export function Kept3({ name }: Kept1) {
  const inner = () => hidden();
  return <button onClick={inner}>{name}</button>;
}
const kept4 = <Kept2 name="x" onClick={() => hidden()} />;
