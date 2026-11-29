let mapping;

export function initialize(data) { mapping = data; }

export function resolve(specifier, context, nextResolve) {
  if (!context.parentURL && specifier === mapping.entry) {
    return nextResolve(mapping.wrapper, context);
  }
  return nextResolve(specifier, context);
}
