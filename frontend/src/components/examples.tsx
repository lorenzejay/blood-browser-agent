/** Prompts to start from. The images are Blood Browser screenshots of each site. */
const EXAMPLES = [
  {
    prompt: "What are the top 3 stories on Hacker News?",
    site: "news.ycombinator.com",
    image: "/examples/hacker-news.webp",
  },
  {
    prompt: "Find the cheapest travel book on Books to Scrape",
    site: "books.toscrape.com",
    image: "/examples/books-to-scrape.webp",
  },
  {
    prompt: "What's new in the latest CrewAI release on GitHub?",
    site: "github.com",
    image: "/examples/crewai-releases.webp",
  },
];

export function Examples({ onPick }: { onPick: (prompt: string) => void }) {
  return (
    <ul aria-label="Examples" className="grid gap-3 sm:grid-cols-3">
      {EXAMPLES.map(({ prompt, site, image }) => (
        <li key={site} className="flex">
          <button
            type="button"
            className="group flex w-full items-center gap-3 rounded-2xl text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:flex-col sm:items-stretch"
            onClick={() => onPick(prompt)}
          >
            <span className="block w-28 shrink-0 overflow-hidden rounded-xl border transition-colors group-hover:border-foreground/40 sm:w-auto">
              <img
                src={image}
                alt=""
                width={640}
                height={400}
                className="block h-auto w-full dark:brightness-85"
              />
            </span>
            <span className="flex min-w-0 flex-col gap-1">
              <span className="text-sm leading-snug font-medium text-pretty">{prompt}</span>
              <span className="truncate text-xs text-muted-foreground">{site}</span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
