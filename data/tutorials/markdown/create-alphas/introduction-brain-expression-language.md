# Introduction to BRAIN Expression Language

> **Category**: Getting Started | **Last Modified**: 2026-09-18T01:08:00.825929-04:00

.summary-card {
    background: #f7f9fb;
    border: 1px solid #eaecf0;
    border-radius: 8px;
    padding: 16px;
    width: fit-content;
    max-width: 760px;
  }
  .summary-header {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
  }
  .summary-icon {
    font-size: 14px;
    color: #704e9c;
  }
  .summary-label {
    font-size: 13px;
    font-weight: 600;
    color: #222733;
  }
  .summary-body {
    font-size: 13px;
    line-height: 140%;
    color: #222733;
    margin: 0;
  }


  

    ✨
    Summary
  


  

    This article introduces Fast Expression, BRAIN’s proprietary language for writing and testing Alpha ideas, and explains why it was designed as a simplified pseudo-code syntax so researchers can focus on investment logic rather than programming mechanics. It walks through the core building blocks—data fields and operators—and the basic punctuation rules needed to write a valid expression.

## What is Fast Expression?

“Fast expression” is a proprietary programming language used by WorldQuant BRAIN that is designed to make it easier to write and test financial models. The language can be thought as a form of pseudo code, which uses natural language and simple programming constructs to convey the logic of the algorithm.

The goal of using “Fast expression” on BRAIN is to provide a clear and concise way to express complex ideas and algorithms that can be easily understood by other developers and researchers. By abstracting away the details of the underlying implementation, it can allow BRAIN users to focus on the high-level logic of their algorithms, rather than getting bogged down in the implementation details.

## Characteristics of Fast Expression

Just like how an English sentence consists of a subject, verb and object; Fast expression can include data fields, operators and numerical values.

### Data fields

Data fields refer to a named collection of data, for example 'open price' or 'close price'.

![Datasets and data fields](https://api.worldquantbrain.com/content/images/IaAoDv9Y8tslj4pCv6M9pFU6TWM=/177/original/dataset_1.png)

### Operators

Operators refer to a set of mathematical techniques required to implement your Alpha ideas.

![Operators](https://api.worldquantbrain.com/content/images/0kiNQvb4d7dnltnIbeuU-K7zL_4=/178/original/Operators_1.png)

## Further Knowledge of Fast Expression

![Punctuation](https://api.worldquantbrain.com/content/images/Qvkynvp_PtZnsLtCWadN9FkSEZ4=/179/original/Punctuation.png)

- ***/**** helps to create block comments that span multiple lines of text, while*** */*** denotes the end of the comment. Comments consist of explanatory text to help understand what the code does. [1]
- ***;*** (semicolon) acts as a semicolon in a sentence, separating the end of one sentence from the beginning of another sentence. For the last line of the code (line 13) ; is not needed. [2]
- The last sentence of the entire expression is the Alpha expression that the BRAIN simulator use to calculate the positions to take in each stock. [3]
Lastly, Fast expression does not have classes, objects, pointers, or functions.

In summary, Fast expression provides a clear and concise way for users to express complex ideas and algorithms. Don’t worry if you’re not familiar with Fast expression yet. With a bit of practice, we believe you’ll pick it up in no time!
