<?xml version="1.0" encoding="UTF-8"?>
<!--
  XSLT 1.0 – chuyển AcademicRegistration (namespace academic) sang FinanceInvoice (namespace finance).
  Chạy được với libxslt (lxml), xsltproc, Saxon, trình duyệt...

  Chuyển đổi gồm:
   - đổi tên/cấu trúc : Student -> Customer, Course -> Line, Credits -> Quantity[@unit]
   - phần tử -> thuộc tính : Line/@no (từ position()), BillingPeriod/@code
   - đổi kiểu/định dạng : xs:dateTime -> xs:date ; số tiền -> 2 chữ số thập phân
   - giá trị tính toán  : Amount = Credits x TuitionPerCredit ; TotalAmount = tổng các Amount
   - giá trị hằng       : currency = VND, PaymentStatus = UNPAID
-->
<xsl:stylesheet version="1.0"
                xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
                xmlns:a="http://ptit.edu.vn/academic"
                xmlns:f="http://ptit.edu.vn/finance"
                exclude-result-prefixes="a">

  <xsl:output method="xml" encoding="UTF-8" indent="yes"/>
  <xsl:strip-space elements="*"/>

  <xsl:param name="currency" select="'VND'"/>

  <!-- ============ Gốc tài liệu ============ -->
  <xsl:template match="/a:AcademicRegistration">
    <f:FinanceInvoice
        invoiceId="INV-{a:Student/a:StudentId}-{a:Semester/a:SemesterId}"
        sourceRegistrationId="{@registrationId}"
        currency="{$currency}"
        issueDate="{substring(@createdAt, 1, 10)}">

      <f:Customer>
        <f:CustomerCode><xsl:value-of select="normalize-space(a:Student/a:StudentId)"/></f:CustomerCode>
        <f:CustomerName><xsl:value-of select="normalize-space(a:Student/a:FullName)"/></f:CustomerName>
        <f:ContactEmail><xsl:value-of select="normalize-space(a:Student/a:Email)"/></f:ContactEmail>
      </f:Customer>

      <f:BillingPeriod code="{a:Semester/a:SemesterId}">
        <xsl:value-of select="normalize-space(a:Semester/a:SemesterName)"/>
      </f:BillingPeriod>

      <f:LineItems>
        <xsl:apply-templates select="a:Courses/a:Course"/>
      </f:LineItems>

      <f:Summary>
        <f:TotalQuantity>
          <xsl:value-of select="format-number(sum(a:Courses/a:Course/a:Credits), '0')"/>
        </f:TotalQuantity>
        <f:TotalAmount>
          <xsl:call-template name="sum-amount">
            <xsl:with-param name="courses" select="a:Courses/a:Course"/>
          </xsl:call-template>
        </f:TotalAmount>
      </f:Summary>

      <f:PaymentStatus>UNPAID</f:PaymentStatus>
    </f:FinanceInvoice>
  </xsl:template>

  <!-- ============ Mỗi Course -> một Line ============ -->
  <xsl:template match="a:Course">
    <f:Line no="{position()}">
      <f:ItemCode><xsl:value-of select="normalize-space(a:CourseId)"/></f:ItemCode>
      <f:Description><xsl:value-of select="normalize-space(a:CourseName)"/></f:Description>
      <f:Quantity unit="credit"><xsl:value-of select="format-number(a:Credits, '0')"/></f:Quantity>
      <f:UnitPrice><xsl:value-of select="format-number(a:TuitionPerCredit, '0.00')"/></f:UnitPrice>
      <f:Amount><xsl:value-of select="format-number(a:Credits * a:TuitionPerCredit, '0.00')"/></f:Amount>
    </f:Line>
  </xsl:template>

  <!--
    XSLT 1.0 không có biến thay đổi được và không sum() được biểu thức tính toán,
    nên tổng Credits x Price của từng Course được cộng dồn bằng đệ quy.
  -->
  <xsl:template name="sum-amount">
    <xsl:param name="courses"/>
    <xsl:param name="acc" select="0"/>
    <xsl:choose>
      <xsl:when test="$courses">
        <xsl:call-template name="sum-amount">
          <xsl:with-param name="courses" select="$courses[position() &gt; 1]"/>
          <xsl:with-param name="acc"
                          select="$acc + $courses[1]/a:Credits * $courses[1]/a:TuitionPerCredit"/>
        </xsl:call-template>
      </xsl:when>
      <xsl:otherwise>
        <xsl:value-of select="format-number($acc, '0.00')"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>
</xsl:stylesheet>
