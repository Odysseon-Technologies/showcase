export function CobaltLinework({ className }: { className: string }) {
  return <svg className={className} viewBox="0 0 480 278" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    {Array.from({ length: 18 }, (_, index) => {
      const offset = index * 13;
      return <path key={index} d={"M " + (-123 + offset) + ",-20 C " + (110 + offset) +
        ",-24 " + (28 + offset) + ",168 " + (223 + offset * .66) +
        ",197 C " + (297 + offset * .63) + ",208 " + (344 + offset * .55) + ",219 " +
        (459 + offset * .42) + ",319"} />;
    })}
  </svg>;
}
