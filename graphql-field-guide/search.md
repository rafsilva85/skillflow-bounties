# query · Catalogue.search

    """Look up products and collections by keyword."""
    search(term: String!, limit: Int! = 10, filter: Filter): [Match!]!

## Arguments

- `term` · `String!` · required
- `limit` · `Int!` · optional, has a default
- `filter` · `Filter` · optional

## Match

    union Match = Product | Collection

## Filter

    input Filter {
      order: Order = NAME
      anyOf: [Filter!]
    }

## Product

    type Product implements Entry {
      id: ID!
      name: String!
      price: Money!
      title: String @deprecated(reason: "Use name")
    }

## Collection

    type Collection implements Entry {
      id: ID!
      name: String!
      children: [Entry!]!
    }

## Order

    enum Order {
      NAME
      PRICE
    }

## Entry

    interface Entry {
      id: ID!
      name: String!
    }

Implementations: `Product`, `Collection`

## Money

    scalar Money
