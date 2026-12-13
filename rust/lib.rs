//! Incremental dependency graph for Django's temporary migration registry.
//! Based on the dependency analysis in django-fastmig (see NOTICE).
use pyo3::prelude::*;
use std::collections::{HashMap, HashSet};

type Key = (String, String);

/// Intern labels once. The traversal uses integer IDs, including through cycles.
#[pyclass(module = "django_fast_migrate._native")]
#[derive(Default)]
struct Planner {
    ids: HashMap<Key, usize>,
    labels: Vec<Key>,
    targets: Vec<HashSet<usize>>,
    incoming: Vec<HashSet<usize>>,
    present: Vec<bool>,
    visited: Vec<u64>,
    generation: u64,
}

impl Planner {
    fn intern(&mut self, key: Key) -> usize {
        if let Some(&id) = self.ids.get(&key) {
            return id;
        }
        let id = self.labels.len();
        self.ids.insert(key.clone(), id);
        self.labels.push(key);
        self.targets.push(HashSet::new());
        self.incoming.push(HashSet::new());
        self.present.push(false);
        self.visited.push(0);
        id
    }

    fn replace(&mut self, id: usize, edges: Vec<Key>) -> Vec<usize> {
        let next: HashSet<_> = edges.into_iter().map(|key| self.intern(key)).collect();
        let mut dirty = vec![id];
        for &target in self.targets[id].difference(&next) {
            self.incoming[target].remove(&id);
            dirty.push(target);
        }
        for &target in next.difference(&self.targets[id]) {
            self.incoming[target].insert(id);
            dirty.push(target);
        }
        self.targets[id] = next;
        dirty
    }

    // A retained model must never point to a newly rendered class in another
    // snapshot. Rebuild the referring models instead of mutating their fields.
    fn affected(&mut self, mut pending: Vec<usize>) -> Vec<Key> {
        self.generation = self.generation.wrapping_add(1);
        if self.generation == 0 {
            self.visited.fill(0);
            self.generation = 1;
        }
        let mut result = Vec::new();
        while let Some(id) = pending.pop() {
            if self.visited[id] == self.generation || !self.present[id] {
                continue;
            }
            self.visited[id] = self.generation;
            result.push(self.labels[id].clone());
            pending.extend(&self.incoming[id]);
        }
        result.sort_unstable();
        result
    }
}

#[pymethods]
impl Planner {
    #[new]
    fn new(rows: Vec<(Key, Vec<Key>)>) -> Self {
        let mut index = Self::default();
        for (key, edges) in rows {
            let id = index.intern(key);
            index.present[id] = true;
            index.replace(id, edges);
        }
        index
    }

    fn update(&mut self, key: Key, edges: Vec<Key>) -> Vec<Key> {
        let id = self.intern(key);
        self.present[id] = true;
        let dirty = self.replace(id, edges);
        self.affected(dirty)
    }

    fn remove(&mut self, key: Key) {
        if let Some(&id) = self.ids.get(&key) {
            self.replace(id, Vec::new());
            self.present[id] = false;
        }
    }
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Planner>()
}

#[cfg(test)]
mod tests {
    use super::*;
    fn key(name: &str) -> Key {
        ("example".to_owned(), name.to_owned())
    }

    #[test]
    fn cycles_diamonds_and_disconnected_components() {
        let mut graph = Planner::new(vec![
            (key("a"), vec![key("c")]),
            (key("b"), vec![key("a")]),
            (key("c"), vec![key("a"), key("b")]),
            (key("d"), vec![]),
        ]);
        assert_eq!(
            graph.update(key("a"), vec![key("c")]),
            vec![key("a"), key("b"), key("c")]
        );
        assert_eq!(graph.update(key("d"), vec![]), vec![key("d")]);
    }

    #[test]
    fn removal_and_recreation_preserve_inbound_edges() {
        let mut graph = Planner::new(vec![(key("book"), vec![key("author")])]);
        assert_eq!(
            graph.update(key("author"), vec![]),
            vec![key("author"), key("book")]
        );
        graph.remove(key("author"));
        assert_eq!(
            graph.update(key("book"), vec![key("author")]),
            vec![key("book")]
        );
        assert_eq!(
            graph.update(key("author"), vec![]),
            vec![key("author"), key("book")]
        );
        graph.remove(key("book"));
        assert_eq!(graph.update(key("author"), vec![]), vec![key("author")]);
    }

    #[test]
    fn changing_a_relation_marks_both_targets() {
        let mut graph = Planner::new(vec![
            (key("a"), vec![]),
            (key("b"), vec![]),
            (key("c"), vec![key("a")]),
        ]);
        assert_eq!(
            graph.update(key("c"), vec![key("b")]),
            vec![key("a"), key("b"), key("c")]
        );
        assert_eq!(graph.update(key("a"), vec![]), vec![key("a")]);
    }
}
