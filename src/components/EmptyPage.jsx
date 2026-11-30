export default function EmptyPage({ title, message = "This page is coming soon." }) {
  return (
    <section className="grid min-h-[60vh] place-items-center rounded-[20px] border border-dashed border-[#E2DFDF] bg-white/80 p-8 text-center">
      <div>
        <h2 className="text-[22px] font-semibold leading-[1.5] text-ink">{title}</h2>
        <p className="mt-2 text-sm text-muted">{message}</p>
      </div>
    </section>
  );
}
