"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { StatusBadge } from "@/components/common/status";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { api } from "@/lib/api";
import { NAVIGATION } from "@/lib/navigation";
import { useUiStore } from "@/stores/ui";

export function CommandPalette() {
  const router = useRouter();
  const open = useUiStore((state) => state.commandOpen);
  const setOpen = useUiStore((state) => state.setCommandOpen);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        setOpen(!useUiStore.getState().commandOpen);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setOpen]);

  const machines = useQuery({
    queryKey: ["machines", "palette"],
    queryFn: ({ signal }) => api.machines({ page_size: 100, sort: "code" }, signal),
    enabled: open,
    staleTime: 60_000,
  });

  const go = (href: string) => {
    setOpen(false);
    router.push(href);
  };

  return (
    <CommandDialog open={open} onOpenChange={setOpen} title="Search" description="Search machines and pages">
      <CommandInput placeholder="Search machines by ID or name, or jump to a page…" />
      <CommandList>
        <CommandEmpty>No matches.</CommandEmpty>
        {machines.data && (
          <CommandGroup heading="Machines">
            {machines.data.items.map((machine) => (
              <CommandItem
                key={machine.id}
                value={`${machine.code} ${machine.name} ${machine.equipment_label}`}
                onSelect={() => go(`/machines/${machine.code}`)}
              >
                <span className="w-14 font-mono text-xs text-primary">{machine.code}</span>
                <span className="truncate">{machine.name}</span>
                <StatusBadge status={machine.status} className="ml-auto text-muted-foreground" />
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {NAVIGATION.map((section) => (
          <CommandGroup key={section.title} heading={section.title}>
            {section.items.map((item) => (
              <CommandItem key={item.href} value={`${section.title} ${item.title}`} onSelect={() => go(item.href)}>
                <item.icon className="text-muted-foreground" />
                {item.title}
              </CommandItem>
            ))}
          </CommandGroup>
        ))}
      </CommandList>
    </CommandDialog>
  );
}
